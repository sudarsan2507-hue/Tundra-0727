"""Pairing, device registration (DEVICE_REGISTER over HTTPS), listing, revocation."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..authentication.device_crypto import b64, encrypt_secret, new_device_secret
from ..authentication.tokens import random_token, sha256_hex
from ..config import get_settings
from ..database.models import AuditLog, Device, PairingToken, RemoteSession
from ..database.session import get_db
from ..protocol.hlp import PROTOCOL_VERSION
from ..services.audit import audit
from ..services.hub import hub
from ..services.serializers import audit_dict, device_dict, iso
from ..services.sessions import end_session, open_session_for_device
from .deps import CurrentUser, client_ip, rate_limit, require

router = APIRouter(prefix="/api/v1", tags=["devices"], dependencies=[Depends(rate_limit)])


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def ws_url() -> str:
    base = get_settings().public_url.rstrip("/")
    return base.replace("https://", "wss://", 1).replace("http://", "ws://", 1) + "/ws/device"


class PairingIn(BaseModel):
    label: str = Field(default="", max_length=128)


@router.post("/pairing", status_code=201)
async def create_pairing(body: PairingIn, request: Request, user: CurrentUser = Depends(require("devices.pair")),
                         db: AsyncSession = Depends(get_db)):
    s = get_settings()
    token = random_token(24)
    p = PairingToken(token_hash=sha256_hex(token), label=body.label, created_by=user.id,
                     expires_at=_now() + timedelta(seconds=s.pairing_ttl_seconds))
    db.add(p)
    await db.commit()
    qr = json.dumps({"hostlink": 1, "server": s.public_url.rstrip("/"), "token": token, "label": body.label},
                    separators=(",", ":"))
    await audit("pairing.created", actor_type="user", actor_id=user.id, ip=client_ip(request),
                detail={"pairing_id": p.id, "label": body.label}, db=db)
    return {"pairing_id": p.id, "token": token, "expires_at": iso(p.expires_at), "qr_payload": qr}


class RegisterIn(BaseModel):
    type: str = Field(default="DEVICE_REGISTER")
    pairing_token: str = Field(min_length=10, max_length=128)
    name: str = Field(min_length=1, max_length=128)
    model: str = Field(default="", max_length=128)
    manufacturer: str = Field(default="", max_length=128)
    android_version: str = Field(default="", max_length=32)
    sdk_int: int = Field(default=0, ge=0, le=1000)
    app_version: str = Field(default="", max_length=32)


@router.post("/devices/register", status_code=201)
async def register_device(body: RegisterIn, request: Request, db: AsyncSession = Depends(get_db)):
    ip = client_ip(request)
    if not await request.app.state.limiter.hit(f"register:{ip}", get_settings().register_rate, get_settings().register_window_seconds):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "too many registration attempts")
    if body.type != "DEVICE_REGISTER":
        raise HTTPException(422, "type must be DEVICE_REGISTER")
    p = (await db.execute(select(PairingToken).where(PairingToken.token_hash == sha256_hex(body.pairing_token)))).scalars().first()
    if p is None or p.used_at is not None or _aware(p.expires_at) < _now():
        await audit("device.register_failed", actor_type="device", ip=ip, detail={"reason": "bad pairing token"}, db=db)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "pairing code invalid, used or expired")
    secret = new_device_secret()
    d = Device(name=body.name, model=body.model, manufacturer=body.manufacturer, android_version=body.android_version,
               sdk_int=body.sdk_int, app_version=body.app_version, secret_enc=encrypt_secret(secret), last_ip=ip)
    db.add(d)
    await db.flush()
    p.used_at, p.device_id = _now(), d.id
    await db.commit()
    await audit("device.registered", actor_type="device", actor_id=d.id, device_id=d.id, ip=ip,
                detail={"name": d.name, "model": d.model, "pairing_id": p.id}, db=db)
    await hub.broadcast({"type": "device.updated", "device": device_dict(d)})
    return {"device_id": d.id, "device_secret": b64(secret), "ws_url": ws_url(), "protocol_version": PROTOCOL_VERSION}


@router.get("/devices")
async def list_devices(_: CurrentUser = Depends(require("devices.read")), db: AsyncSession = Depends(get_db)):
    devices = (await db.execute(select(Device).order_by(Device.created_at))).scalars().all()
    return [device_dict(d) for d in devices]


@router.get("/devices/{device_id}")
async def get_device(device_id: str, _: CurrentUser = Depends(require("devices.read")), db: AsyncSession = Depends(get_db)):
    d = await db.get(Device, device_id)
    if d is None:
        raise HTTPException(404, "device not found")
    out = device_dict(d)
    sess = await open_session_for_device(db, device_id)
    out["open_session_id"] = sess.id if sess else None
    return out


class DevicePatch(BaseModel):
    name: str = Field(min_length=1, max_length=128)


@router.patch("/devices/{device_id}")
async def rename_device(device_id: str, body: DevicePatch, request: Request,
                        user: CurrentUser = Depends(require("devices.edit")), db: AsyncSession = Depends(get_db)):
    d = await db.get(Device, device_id)
    if d is None:
        raise HTTPException(404, "device not found")
    d.name = body.name
    await db.commit()
    await audit("device.renamed", actor_type="user", actor_id=user.id, device_id=d.id, ip=client_ip(request),
                detail={"name": d.name}, db=db)
    await hub.broadcast({"type": "device.updated", "device": device_dict(d)})
    return device_dict(d)


@router.post("/devices/{device_id}/revoke")
async def revoke_device(device_id: str, request: Request, user: CurrentUser = Depends(require("devices.revoke")),
                        db: AsyncSession = Depends(get_db)):
    d = await db.get(Device, device_id)
    if d is None:
        raise HTTPException(404, "device not found")
    sess = await open_session_for_device(db, device_id)
    if sess:
        await end_session(db, sess, by="host", reason="device revoked", actor_id=user.id)
    d.status, d.revoked_at = "revoked", _now()
    d.secret_enc = encrypt_secret(new_device_secret())  # old credential becomes useless
    await db.commit()
    await hub.disconnect_device(device_id, 4403, "device revoked")
    await audit("device.revoked", actor_type="user", actor_id=user.id, device_id=d.id, ip=client_ip(request), db=db)
    await hub.broadcast({"type": "device.updated", "device": device_dict(d)})
    return device_dict(d)


@router.get("/stats")
async def stats(_: CurrentUser = Depends(require("devices.read")), db: AsyncSession = Depends(get_db)):
    devices = (await db.execute(select(Device).where(Device.status == "paired"))).scalars().all()
    online = sum(1 for d in devices if hub.is_online(d.id))
    active = (await db.execute(select(func.count()).select_from(RemoteSession).where(RemoteSession.state == "active"))).scalar_one()
    recent = (await db.execute(select(AuditLog).order_by(AuditLog.id.desc()).limit(15))).scalars().all()
    return {"registered": len(devices), "online": online, "offline": len(devices) - online,
            "active_sessions": active, "recent_activity": [audit_dict(a) for a in recent]}


@router.get("/audit")
async def audit_log(device_id: str | None = None, session_id: str | None = None, limit: int = 100, before_id: int | None = None,
                    _: CurrentUser = Depends(require("audit.read")), db: AsyncSession = Depends(get_db)):
    q = select(AuditLog).order_by(AuditLog.id.desc()).limit(max(1, min(limit, 500)))
    if device_id:
        q = q.where(AuditLog.device_id == device_id)
    if session_id:
        q = q.where(AuditLog.session_id == session_id)
    if before_id:
        q = q.where(AuditLog.id < before_id)
    return [audit_dict(a) for a in (await db.execute(q)).scalars().all()]
