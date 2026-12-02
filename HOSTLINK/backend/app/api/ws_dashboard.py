"""Dashboard live channel (WSS, JWT-authenticated in the first message).

Client -> server messages (JSON):
  {"type": "auth", "token": "<jwt>"}
  {"type": "session.join", "session_id": "..."}
  {"type": "session.leave", "session_id": "..."}
  {"type": "signal", "session_id": "...", "data": {kind, sdp?, candidate?}}
  {"type": "stream.start", "session_id": "...", "data": {"max_width": 720, "max_fps": 15, "max_kbps": 1500}}
  {"type": "stream.stop", "session_id": "..."}
  {"type": "input", "session_id": "...", "data": {RemoteInput}}
  {"type": "ping"}
Server -> client events: device.updated, session.updated, signal, stream.state, command.result, file.updated, error, pong
"""
from __future__ import annotations

import asyncio
import json
import logging

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field, ValidationError

from ..authentication.rbac import has_permission
from ..config import get_settings
from ..database.models import RemoteSession
from ..database.session import session_factory
from ..protocol.hlp import MessageType, RemoteInputIn, WebRtcSignalPayload, to_payload
from ..services.audit import audit
from ..services.hub import DashboardConnection, hub
from ..services.serializers import session_dict
from ..services.sessions import SessionError, require_active
from ..services.turn import ice_servers
from .deps import user_from_token

log = logging.getLogger("hostlink.ws.dashboard")
router = APIRouter()


class StreamOpts(BaseModel):
    max_width: int = Field(default=720, ge=240, le=1920)
    max_fps: int = Field(default=15, ge=1, le=30)
    max_kbps: int = Field(default=1500, ge=100, le=8000)


@router.websocket("/ws/dashboard")
async def dashboard_socket(ws: WebSocket) -> None:
    await ws.accept()
    try:
        first = json.loads(await asyncio.wait_for(ws.receive_text(), 10))
        if first.get("type") != "auth" or not isinstance(first.get("token"), str):
            raise ValueError("expected auth")
        async with session_factory()() as db:
            user = await user_from_token(first["token"], db)
    except (asyncio.TimeoutError, ValueError, json.JSONDecodeError, HTTPException):
        await ws.send_text(json.dumps({"type": "error", "message": "authentication required"}))
        await ws.close(4401)
        return
    except WebSocketDisconnect:
        return

    conn = DashboardConnection(ws=ws, user_id=user.id, username=user.username, role=user.role)
    hub.add_dashboard(conn)
    await conn.send({"type": "hello", "user": {"id": user.id, "username": user.username, "role": user.role}})
    limiter = ws.app.state.limiter
    try:
        while True:
            raw = await ws.receive_text()
            if len(raw) > 128 * 1024:
                await conn.send({"type": "error", "message": "message too large"})
                continue
            if not await limiter.hit(f"dash:{id(conn)}", 400, 10):
                await conn.send({"type": "error", "message": "rate limited"})
                continue
            try:
                msg = json.loads(raw)
                await _handle(conn, msg)
            except (json.JSONDecodeError, ValidationError, KeyError, TypeError) as e:
                await conn.send({"type": "error", "message": f"invalid message: {e}"[:300]})
            except SessionError as e:
                await conn.send({"type": "error", "message": e.message, "session_id": msg.get("session_id")})
    except WebSocketDisconnect:
        pass
    except Exception:
        log.exception("dashboard socket error")
    finally:
        hub.remove_dashboard(conn)


async def _session_for(conn: DashboardConnection, session_id: str, capability: str | None) -> RemoteSession:
    if not has_permission(conn.role, "sessions.control"):
        raise SessionError(403, "role cannot control sessions")
    async with session_factory()() as db:
        sess = await require_active(db, session_id, capability)
    if conn.role != "admin" and sess.user_id != conn.user_id:
        raise SessionError(403, "session belongs to another user")
    return sess


async def _handle(conn: DashboardConnection, msg: dict) -> None:
    t = msg.get("type")
    if t == "ping":
        await conn.send({"type": "pong"})
        return
    if t == "session.join":
        sid = str(msg["session_id"])
        async with session_factory()() as db:
            sess = await db.get(RemoteSession, sid)
        if sess is None:
            raise SessionError(404, "session not found")
        if conn.role != "admin" and sess.user_id != conn.user_id:
            raise SessionError(403, "session belongs to another user")
        conn.sessions.add(sid)
        await conn.send({"type": "session.updated", "session": session_dict(sess)})
        return
    if t == "session.leave":
        conn.sessions.discard(str(msg["session_id"]))
        return

    sid = str(msg["session_id"])
    if sid not in conn.sessions:
        raise SessionError(409, "join the session first")
    if t == "signal":
        data = WebRtcSignalPayload.model_validate(msg["data"])
        sess = await _session_for(conn, sid, "screen")
        await hub.send_to_device(sess.device_id, MessageType.WEBRTC_SIGNAL, to_payload(data), session_id=sid)
    elif t == "stream.start":
        opts = StreamOpts.model_validate(msg.get("data") or {})
        sess = await _session_for(conn, sid, "screen")
        ok = await hub.send_to_device(sess.device_id, MessageType.SCREEN_STREAM_START, {
            **opts.model_dump(), "ice_servers": ice_servers(f"dev-{sess.device_id[:8]}"),
        }, session_id=sid)
        await conn.send({"type": "stream.requested", "session_id": sid, "ok": ok,
                         "ice_servers": ice_servers(f"user-{conn.user_id[:8]}")})
        await audit("stream.start", actor_type="user", actor_id=conn.user_id, device_id=sess.device_id, session_id=sid,
                    detail=opts.model_dump())
    elif t == "stream.stop":
        sess = await _session_for(conn, sid, None)
        await hub.send_to_device(sess.device_id, MessageType.SCREEN_STREAM_STOP, {}, session_id=sid)
        await audit("stream.stop", actor_type="user", actor_id=conn.user_id, device_id=sess.device_id, session_id=sid)
    elif t == "input":
        data = RemoteInputIn.model_validate(msg["data"])
        if not await asyncio.shield(_input_rate_ok(conn)):
            raise SessionError(429, "input rate limited")
        sess = await _session_for(conn, sid, "remote_input")
        await hub.send_to_device(sess.device_id, MessageType.REMOTE_INPUT, to_payload(data), session_id=sid)
    else:
        raise SessionError(400, f"unknown message type {t!r}")


async def _input_rate_ok(conn: DashboardConnection) -> bool:
    return await conn.ws.app.state.limiter.hit(f"input:{conn.user_id}", 40, 1)
