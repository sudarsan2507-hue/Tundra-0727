"""Device control channel: WSS + HLP v1 (authenticated, MAC'd, replay protected)."""
from __future__ import annotations

import asyncio
import logging
import secrets
import time
from datetime import datetime, timezone

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from ..authentication import device_crypto as dc
from ..config import get_settings
from ..database.models import Device
from ..database.session import session_factory
from ..protocol.hlp import (
    SUPPORTED_VERSIONS, AckPayload, AuthHello, AuthResponse, Body, CommandResponsePayload, DeviceStatusPayload,
    ErrorCode, FileTransferStatusPayload, MessageType, ProtocolError, ReplayGuard, SessionAcceptPayload,
    SessionEndPayload, WebRtcSignalPayload, decode_frame, encode_frame, make_body, to_payload,
)
from ..services import files as file_service
from ..services import sessions as session_service
from ..services.audit import audit
from ..services.hub import DeviceConnection, hub
from ..services.serializers import device_dict

log = logging.getLogger("hostlink.ws.device")
router = APIRouter()

AUTH_TIMEOUT = 15


def _ip(ws: WebSocket) -> str:
    xff = ws.headers.get("x-forwarded-for") if get_settings().trust_proxy_headers else None
    if xff:
        return xff.split(",")[0].strip()[:64]
    return ws.client.host if ws.client else "unknown"


async def _send_plain(ws: WebSocket, mtype: MessageType, payload: dict, seq: int) -> None:
    await ws.send_text(encode_frame(make_body(mtype, payload, seq=seq), None))


async def _fail(ws: WebSocket, code: ErrorCode, message: str, close_code: int) -> None:
    try:
        await _send_plain(ws, MessageType.ERROR, {"code": code.value, "message": message, "fatal": True}, 0)
        await ws.close(code=close_code, reason=message[:100])
    except Exception:
        pass


async def _handshake(ws: WebSocket, ip: str) -> DeviceConnection | None:
    s = get_settings()
    limiter = ws.app.state.limiter
    if not await limiter.hit(f"devauth:{ip}", 30, 60):
        await _fail(ws, ErrorCode.RATE_LIMITED, "too many connection attempts", 4429)
        return None
    try:
        hello_body = decode_frame(await asyncio.wait_for(ws.receive_text(), AUTH_TIMEOUT), None)
        if hello_body.type != MessageType.DEVICE_AUTH:
            raise ProtocolError(ErrorCode.AUTH_FAILED, "expected DEVICE_AUTH hello", fatal=True)
        hello = AuthHello.model_validate(hello_body.payload)
    except (ProtocolError, ValidationError, asyncio.TimeoutError) as e:
        await _fail(ws, ErrorCode.AUTH_FAILED, f"bad hello: {e}", 4400)
        return None

    version = next((v for v in hello.versions if v in SUPPORTED_VERSIONS), None)
    if version is None:
        await _fail(ws, ErrorCode.UNSUPPORTED_VERSION, f"server supports {list(SUPPORTED_VERSIONS)}", 4426)
        return None

    async with session_factory()() as db:
        device = await db.get(Device, hello.device_id)
    if device is None:
        await audit("device.auth_failed", actor_type="device", actor_id=hello.device_id, ip=ip, detail={"reason": "unknown device"})
        await _fail(ws, ErrorCode.AUTH_FAILED, "unknown device", 4401)
        return None
    if device.status == "revoked":
        await audit("device.auth_failed", actor_type="device", actor_id=device.id, device_id=device.id, ip=ip, detail={"reason": "revoked"})
        await _fail(ws, ErrorCode.REVOKED, "device has been revoked; pair again", 4403)
        return None
    try:
        secret = dc.decrypt_secret(device.secret_enc)
    except ValueError:
        log.error("cannot decrypt secret for %s (data key changed?)", device.id)
        await _fail(ws, ErrorCode.AUTH_FAILED, "credential unusable; pair again", 4401)
        return None

    server_nonce = secrets.token_hex(16)
    await _send_plain(ws, MessageType.DEVICE_AUTH, {"stage": "challenge", "server_nonce": server_nonce, "version": version}, 1)
    try:
        resp_body = decode_frame(await asyncio.wait_for(ws.receive_text(), AUTH_TIMEOUT), None)
        resp = AuthResponse.model_validate(resp_body.payload)
    except (ProtocolError, ValidationError, asyncio.TimeoutError) as e:
        await _fail(ws, ErrorCode.AUTH_FAILED, f"bad auth response: {e}", 4400)
        return None
    expected = dc.auth_proof(secret, version, device.id, hello.client_nonce, server_nonce)
    if not secrets.compare_digest(expected, resp.proof):
        await audit("device.auth_failed", actor_type="device", actor_id=device.id, device_id=device.id, ip=ip, detail={"reason": "bad proof"})
        await _fail(ws, ErrorCode.AUTH_FAILED, "authentication failed", 4401)
        return None

    key = dc.derive_message_key(secret, hello.client_nonce, server_nonce)
    conn = DeviceConnection(ws=ws, device_id=device.id, key=key, ip=ip, version=version,
                            guard=ReplayGuard(s.clock_skew_seconds), out_seq=1)
    async with session_factory()() as db:
        open_sess = await session_service.open_session_for_device(db, device.id)
    await conn.send(MessageType.DEVICE_AUTH, {
        "stage": "ok",
        "server_proof": dc.server_proof(secret, version, device.id, hello.client_nonce, server_nonce),
        "heartbeat_interval": s.heartbeat_interval_seconds,
        "server_time": int(time.time() * 1000),
        "open_session": ({"id": open_sess.id, "state": open_sess.state, "granted": open_sess.granted}
                         if open_sess else None),
    })
    return conn


@router.websocket("/ws/device")
async def device_socket(ws: WebSocket) -> None:
    await ws.accept()
    ip = _ip(ws)
    conn = await _handshake(ws, ip)
    if conn is None:
        return
    s = get_settings()
    await hub.register_device(conn)
    async with session_factory()() as db:
        d = await db.get(Device, conn.device_id)
        d.last_seen, d.last_ip = datetime.now(timezone.utc), ip
        await db.commit()
        await hub.broadcast({"type": "device.updated", "device": device_dict(d)})
    await audit("device.connected", actor_type="device", actor_id=conn.device_id, device_id=conn.device_id, ip=ip,
                detail={"version": conn.version})
    limiter = ws.app.state.limiter
    try:
        while True:
            raw = await ws.receive_text()
            conn.last_rx = time.monotonic()
            try:
                if not await limiter.hit(f"devmsg:{conn.device_id}", s.device_msg_rate, s.device_msg_window_seconds):
                    raise ProtocolError(ErrorCode.RATE_LIMITED, "message rate exceeded")
                body = decode_frame(raw, conn.key)
                conn.guard.check(body)
                await _dispatch(conn, body)
            except ProtocolError as e:
                log.warning("device %s protocol error %s: %s", conn.device_id, e.code.value, e.message)
                await conn.send(MessageType.ERROR, {"code": e.code.value, "message": e.message, "fatal": e.fatal})
                if e.fatal:
                    await audit("device.protocol_violation", actor_type="device", actor_id=conn.device_id,
                                device_id=conn.device_id, ip=ip, detail={"code": e.code.value, "message": e.message})
                    await conn.close(4400, e.code.value)
                    break
            except ValidationError as e:
                await conn.send(MessageType.ERROR, {"code": ErrorCode.INVALID_PAYLOAD.value,
                                                    "message": e.errors()[0]["msg"], "fatal": False})
    except WebSocketDisconnect:
        pass
    except Exception:
        log.exception("device socket %s crashed", conn.device_id)
    finally:
        if hub.unregister_device(conn):
            async with session_factory()() as db:
                d = await db.get(Device, conn.device_id)
                if d is not None:
                    d.last_seen = datetime.now(timezone.utc)
                    await db.commit()
                    await hub.broadcast({"type": "device.updated", "device": device_dict(d)})
            await audit("device.disconnected", actor_type="device", actor_id=conn.device_id, device_id=conn.device_id, ip=ip)


async def _dispatch(conn: DeviceConnection, body: Body) -> None:
    t = body.type
    if body.ack and t != MessageType.ACK:
        await conn.send(MessageType.ACK, {"ref": body.id})

    if t == MessageType.DEVICE_HEARTBEAT:
        await conn.send(MessageType.DEVICE_HEARTBEAT, {"pong": body.id, "server_time": int(time.time() * 1000)})
        if body.payload:
            await _store_status(conn, DeviceStatusPayload.model_validate(body.payload), quiet=True)
    elif t == MessageType.DEVICE_STATUS:
        await _store_status(conn, DeviceStatusPayload.model_validate(body.payload))
    elif t == MessageType.ACK:
        conn.resolve_ack(AckPayload.model_validate(body.payload).ref)
    elif t == MessageType.SESSION_ACCEPT:
        p = SessionAcceptPayload.model_validate(body.payload)
        await session_service.device_accepted(conn.device_id, body.session_id, p.granted)
    elif t == MessageType.SESSION_REJECT:
        p = SessionEndPayload.model_validate(body.payload)
        await session_service.device_rejected(conn.device_id, body.session_id, p.reason)
    elif t == MessageType.SESSION_END:
        p = SessionEndPayload.model_validate(body.payload)
        await session_service.device_ended(conn.device_id, body.session_id, p.reason)
    elif t == MessageType.COMMAND_RESPONSE:
        p = CommandResponsePayload.model_validate(body.payload)
        if not hub.resolve_command(p.command_id, to_payload(p)):
            log.info("late/unknown command response %s from %s", p.command_id, conn.device_id)
    elif t == MessageType.WEBRTC_SIGNAL:
        p = WebRtcSignalPayload.model_validate(body.payload)
        await _check_session(conn, body.session_id)
        await hub.to_session(body.session_id, {"type": "signal", "session_id": body.session_id, "data": to_payload(p)})
    elif t in (MessageType.SCREEN_STREAM_START, MessageType.SCREEN_STREAM_STOP):
        # Device reports stream state changes (e.g. owner revoked screen capture).
        await _check_session(conn, body.session_id)
        await hub.to_session(body.session_id, {"type": "stream.state", "session_id": body.session_id,
                                               "active": t == MessageType.SCREEN_STREAM_START, "info": body.payload})
    elif t == MessageType.FILE_TRANSFER_STATUS:
        p = FileTransferStatusPayload.model_validate(body.payload)
        async with session_factory()() as db:
            await file_service.device_status(conn.device_id, to_payload(p), db)
    elif t == MessageType.ERROR:
        log.warning("device %s reported error: %s", conn.device_id, body.payload)
        if body.session_id:
            # e.g. "no editable field is focused" for text input: show it to the operator
            await hub.to_session(body.session_id, {
                "type": "error", "session_id": body.session_id, "source": "device",
                "code": str(body.payload.get("code", ""))[:64], "message": str(body.payload.get("message", ""))[:300]})
    else:
        raise ProtocolError(ErrorCode.INVALID_PAYLOAD, f"{t.value} not accepted from devices")


async def _check_session(conn: DeviceConnection, session_id: str | None) -> None:
    if not session_id:
        raise ProtocolError(ErrorCode.NO_SESSION, "session_id required")
    async with session_factory()() as db:
        from ..database.models import RemoteSession

        sess = await db.get(RemoteSession, session_id)
    if sess is None or sess.device_id != conn.device_id or sess.state != "active":
        raise ProtocolError(ErrorCode.NO_SESSION, "no active session")


async def _store_status(conn: DeviceConnection, p: DeviceStatusPayload, quiet: bool = False) -> None:
    async with session_factory()() as db:
        d = await db.get(Device, conn.device_id)
        if d is None:
            return
        data = to_payload(p)
        status = dict(d.last_status or {})
        for k in ("battery_percent", "charging", "network", "storage"):
            if k in data:
                status[k] = data[k]
        d.last_status = status
        if p.capabilities is not None:
            d.capabilities = p.capabilities
        for attr in ("android_version", "sdk_int", "model", "manufacturer", "app_version"):
            if data.get(attr) is not None:
                setattr(d, attr, data[attr])
        d.last_seen = datetime.now(timezone.utc)
        await db.commit()
        await hub.broadcast({"type": "device.updated", "device": device_dict(d)})
