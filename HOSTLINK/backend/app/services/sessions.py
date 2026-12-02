"""Remote assistance session lifecycle."""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import get_settings
from ..database.models import FileTransfer, RemoteSession
from ..database.session import session_factory
from ..protocol.hlp import MessageType
from .audit import audit
from .hub import hub
from .serializers import session_dict

log = logging.getLogger("hostlink.sessions")

OPEN_STATES = ("requested", "active")
CAPABILITIES = ("screen", "remote_input", "device_info", "apps", "files")


class SessionError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: datetime | None) -> datetime | None:
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


async def open_session_for_device(db: AsyncSession, device_id: str) -> RemoteSession | None:
    res = await db.execute(select(RemoteSession).where(RemoteSession.device_id == device_id,
                                                       RemoteSession.state.in_(OPEN_STATES)))
    return res.scalars().first()


async def request_session(db: AsyncSession, device_id: str, user_id: str, username: str,
                          capabilities: list[str] | None = None, ip: str | None = None) -> RemoteSession:
    s = get_settings()
    if not hub.is_online(device_id):
        raise SessionError(409, "device is offline")
    existing = await open_session_for_device(db, device_id)
    if existing is not None:
        raise SessionError(409, f"device already has a {existing.state} session")
    caps = [c for c in (capabilities or list(CAPABILITIES)) if c in CAPABILITIES]
    sess = RemoteSession(device_id=device_id, user_id=user_id, state="requested")
    db.add(sess)
    await db.commit()
    ok = await hub.send_to_device(device_id, MessageType.SESSION_REQUEST, {
        "requested_by": username,
        "capabilities": caps,
        "max_minutes": s.session_max_minutes,
        "timeout_seconds": s.session_request_timeout_seconds,
    }, session_id=sess.id)
    if not ok:
        sess.state, sess.reason, sess.ended_at = "ended", "device unreachable", _now()
        await db.commit()
        raise SessionError(409, "device unreachable")
    await audit("session.requested", actor_type="user", actor_id=user_id, device_id=device_id, session_id=sess.id,
                ip=ip, detail={"capabilities": caps}, db=db)
    await hub.broadcast({"type": "session.updated", "session": session_dict(sess)})
    return sess


async def device_accepted(device_id: str, session_id: str | None, granted: dict[str, bool]) -> None:
    async with session_factory()() as db:
        sess = await db.get(RemoteSession, session_id) if session_id else None
        if sess is None or sess.device_id != device_id or sess.state != "requested":
            log.warning("SESSION_ACCEPT for unknown/invalid session %s from %s", session_id, device_id)
            return
        now = _now()
        sess.state = "active"
        sess.started_at = now
        sess.expires_at = now + timedelta(minutes=get_settings().session_max_minutes)
        sess.granted = {k: bool(granted.get(k)) for k in CAPABILITIES}
        await db.commit()
        await audit("session.accepted", actor_type="device", actor_id=device_id, device_id=device_id,
                    session_id=sess.id, detail={"granted": sess.granted}, db=db)
        await hub.broadcast({"type": "session.updated", "session": session_dict(sess)})


async def device_rejected(device_id: str, session_id: str | None, reason: str) -> None:
    async with session_factory()() as db:
        sess = await db.get(RemoteSession, session_id) if session_id else None
        if sess is None or sess.device_id != device_id or sess.state != "requested":
            return
        sess.state, sess.reason, sess.ended_at, sess.ended_by = "rejected", reason or "rejected by device owner", _now(), "device"
        await db.commit()
        await audit("session.rejected", actor_type="device", actor_id=device_id, device_id=device_id,
                    session_id=sess.id, detail={"reason": sess.reason}, db=db)
        await hub.broadcast({"type": "session.updated", "session": session_dict(sess)})


async def end_session(db: AsyncSession, sess: RemoteSession, *, by: str, reason: str, actor_id: str = "",
                      notify_device: bool = True, ip: str | None = None) -> RemoteSession:
    if sess.state not in OPEN_STATES:
        return sess
    final = "expired" if by == "system" and sess.state == "requested" else "ended"
    sess.state, sess.reason, sess.ended_at, sess.ended_by = final, reason, _now(), by
    # cancel unfinished transfers of this session
    res = await db.execute(select(FileTransfer).where(FileTransfer.session_id == sess.id,
                                                      FileTransfer.state.in_(("pending", "uploading", "ready", "transferring"))))
    for t in res.scalars():
        t.state, t.error, t.updated_at = "cancelled", "session ended", _now()
    await db.commit()
    if notify_device:
        await hub.send_to_device(sess.device_id, MessageType.SESSION_END, {"reason": reason}, session_id=sess.id)
    await audit("session.ended", actor_type={"host": "user"}.get(by, by), actor_id=actor_id or sess.device_id,
                device_id=sess.device_id, session_id=sess.id, ip=ip, detail={"reason": reason, "by": by}, db=db)
    await hub.broadcast({"type": "session.updated", "session": session_dict(sess)})
    return sess


async def device_ended(device_id: str, session_id: str | None, reason: str) -> None:
    async with session_factory()() as db:
        sess = await db.get(RemoteSession, session_id) if session_id else None
        if sess is None or sess.device_id != device_id:
            return
        await end_session(db, sess, by="device", reason=reason or "ended by device owner", notify_device=False)


async def require_active(db: AsyncSession, session_id: str, capability: str | None = None) -> RemoteSession:
    sess = await db.get(RemoteSession, session_id)
    if sess is None:
        raise SessionError(404, "session not found")
    if sess.state != "active":
        raise SessionError(409, f"session is {sess.state}")
    exp = _aware(sess.expires_at)
    if exp and exp < _now():
        await end_session(db, sess, by="system", reason="session expired")
        raise SessionError(409, "session expired")
    if capability and not (sess.granted or {}).get(capability):
        raise SessionError(403, f"device owner did not grant '{capability}'")
    return sess


async def sweep_once() -> None:
    """Expire stale requests/sessions and drop dead device sockets."""
    s = get_settings()
    now = _now()
    async with session_factory()() as db:
        res = await db.execute(select(RemoteSession).where(RemoteSession.state.in_(OPEN_STATES)))
        for sess in res.scalars().all():
            if sess.state == "requested":
                if _aware(sess.requested_at) < now - timedelta(seconds=s.session_request_timeout_seconds):
                    await end_session(db, sess, by="system", reason="device did not respond to session request")
            elif _aware(sess.expires_at) and _aware(sess.expires_at) < now:
                await end_session(db, sess, by="system", reason="session expired")
    mono = time.monotonic()
    for conn in list(hub.devices.values()):
        if mono - conn.last_rx > s.heartbeat_grace_seconds:
            log.info("device %s missed heartbeats; closing", conn.device_id)
            await conn.close(4408, "heartbeat timeout")
            hub.unregister_device(conn)


async def sweeper(stop: asyncio.Event, interval: float = 5.0) -> None:
    while not stop.is_set():
        try:
            await sweep_once()
        except Exception:
            log.exception("session sweeper error")
        try:
            await asyncio.wait_for(stop.wait(), interval)
        except asyncio.TimeoutError:
            pass
