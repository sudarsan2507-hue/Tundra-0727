"""File-transfer coordination.

Bytes never travel over the control WebSocket. Instead the server issues a one-time
random transfer token (sent to the device inside an authenticated HLP message) and
the device uploads/downloads over HTTPS. Integrity is verified with SHA-256 on both ends.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession

from ..authentication.tokens import random_token, sha256_hex
from ..config import get_settings
from ..database.models import FileTransfer, RemoteSession
from ..protocol.hlp import MessageType
from .audit import audit
from .hub import hub
from .serializers import transfer_dict
from .sessions import SessionError

log = logging.getLogger("hostlink.files")

ACTIVE_STATES = ("pending", "uploading", "ready", "transferring")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def safe_filename(name: str) -> str:
    name = os.path.basename(name.replace("\\", "/")).strip()
    name = re.sub(r"[\x00-\x1f\x7f/]", "_", name)
    name = name.lstrip(".") or "file"
    return name[:200]


def storage_path(transfer_id: str) -> Path:
    d = Path(get_settings().file_storage_dir)
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{transfer_id}.bin"


async def _store_stream(path: Path, chunks: AsyncIterator[bytes], limit: int,
                        on_progress=None) -> tuple[int, str]:
    h = hashlib.sha256()
    size = 0
    tmp = path.with_suffix(".part")
    try:
        # file I/O runs in a worker thread so it never blocks the event loop
        f = await asyncio.to_thread(tmp.open, "wb")
        try:
            async for chunk in chunks:
                size += len(chunk)
                if size > limit:
                    raise SessionError(413, "file too large")
                h.update(chunk)
                await asyncio.to_thread(f.write, chunk)
                if on_progress:
                    await on_progress(size)
        finally:
            await asyncio.to_thread(f.close)
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()
    return size, h.hexdigest()


async def create_to_device(db: AsyncSession, sess: RemoteSession, user_id: str, filename: str,
                           chunks: AsyncIterator[bytes], ip: str | None = None) -> FileTransfer:
    token = random_token()
    t = FileTransfer(session_id=sess.id, device_id=sess.device_id, direction="to_device",
                     filename=safe_filename(filename), state="uploading", token_hash=sha256_hex(token))
    db.add(t)
    await db.commit()
    path = storage_path(t.id)
    try:
        size, digest = await _store_stream(path, chunks, get_settings().max_file_bytes)
    except Exception as e:
        t.state, t.error = "failed", str(getattr(e, "message", e))[:255]
        await db.commit()
        raise
    t.size, t.sha256, t.storage_path, t.state, t.updated_at = size, digest, str(path), "ready", _now()
    await db.commit()
    sent = await hub.send_to_device(sess.device_id, MessageType.FILE_TRANSFER_REQUEST, {
        "transfer_id": t.id, "direction": "to_device", "filename": t.filename, "size": size, "sha256": digest,
        "url": f"/api/v1/transfers/{t.id}/content", "token": token,
    }, session_id=sess.id)
    if not sent:
        t.state, t.error = "failed", "device offline"
        await db.commit()
    await audit("file.offered", actor_type="user", actor_id=user_id, device_id=sess.device_id, session_id=sess.id,
                ip=ip, detail={"transfer_id": t.id, "filename": t.filename, "size": size, "sha256": digest}, db=db)
    await hub.to_session(sess.id, {"type": "file.updated", "transfer": transfer_dict(t)})
    return t


async def create_from_device(db: AsyncSession, sess: RemoteSession, user_id: str, note: str = "",
                             ip: str | None = None) -> FileTransfer:
    token = random_token()
    t = FileTransfer(session_id=sess.id, device_id=sess.device_id, direction="from_device", state="pending",
                     token_hash=sha256_hex(token))
    db.add(t)
    await db.commit()
    sent = await hub.send_to_device(sess.device_id, MessageType.FILE_TRANSFER_REQUEST, {
        "transfer_id": t.id, "direction": "from_device", "note": note[:200],
        "url": f"/api/v1/transfers/{t.id}/content", "token": token,
        "max_bytes": get_settings().max_file_bytes,
    }, session_id=sess.id)
    if not sent:
        t.state, t.error = "failed", "device offline"
        await db.commit()
    await audit("file.requested", actor_type="user", actor_id=user_id, device_id=sess.device_id, session_id=sess.id,
                ip=ip, detail={"transfer_id": t.id}, db=db)
    await hub.to_session(sess.id, {"type": "file.updated", "transfer": transfer_dict(t)})
    return t


async def check_device_token(db: AsyncSession, transfer_id: str, token: str | None, direction: str) -> FileTransfer:
    t = await db.get(FileTransfer, transfer_id)
    if t is None or not token or t.token_hash != sha256_hex(token) or t.direction != direction:
        raise SessionError(403, "invalid transfer token")
    if t.state not in ACTIVE_STATES:
        raise SessionError(409, f"transfer is {t.state}")
    sess = await db.get(RemoteSession, t.session_id)
    if sess is None or sess.state != "active":
        raise SessionError(409, "session not active")
    return t


async def receive_from_device(db: AsyncSession, t: FileTransfer, filename: str, expected_sha: str,
                              chunks: AsyncIterator[bytes], ip: str | None = None) -> FileTransfer:
    t.filename, t.state, t.updated_at = safe_filename(filename or "upload.bin"), "transferring", _now()
    await db.commit()
    await hub.to_session(t.session_id, {"type": "file.updated", "transfer": transfer_dict(t)})
    path = storage_path(t.id)
    last = {"n": 0}

    async def progress(n: int) -> None:
        if n - last["n"] >= 512 * 1024:
            last["n"] = n
            t.progress = n
            await hub.to_session(t.session_id, {"type": "file.updated", "transfer": transfer_dict(t)})

    try:
        size, digest = await _store_stream(path, chunks, get_settings().max_file_bytes, progress)
    except Exception as e:
        t.state, t.error = "failed", str(getattr(e, "message", e))[:255]
        await db.commit()
        await hub.to_session(t.session_id, {"type": "file.updated", "transfer": transfer_dict(t)})
        raise
    await db.refresh(t)
    if t.state == "cancelled":
        path.unlink(missing_ok=True)
        raise SessionError(409, "transfer cancelled")
    t.size, t.sha256, t.progress, t.storage_path, t.updated_at = size, digest, size, str(path), _now()
    if expected_sha and expected_sha.lower() != digest:
        t.state, t.error = "failed", "sha256 mismatch"
        path.unlink(missing_ok=True)
    else:
        t.state = "completed"
    await db.commit()
    await audit("file.received", actor_type="device", actor_id=t.device_id, device_id=t.device_id,
                session_id=t.session_id, ip=ip,
                detail={"transfer_id": t.id, "filename": t.filename, "size": size, "sha256": digest, "state": t.state}, db=db)
    await hub.to_session(t.session_id, {"type": "file.updated", "transfer": transfer_dict(t)})
    if t.state == "failed":
        raise SessionError(422, "sha256 mismatch")
    return t


async def device_status(device_id: str, payload: dict, db: AsyncSession) -> None:
    t = await db.get(FileTransfer, payload["transfer_id"])
    if t is None or t.device_id != device_id or t.state not in ACTIVE_STATES:
        return
    state = payload["state"]
    if t.direction == "from_device" and state == "completed":
        return  # completion of uploads is decided by the server after hash verification
    t.state = state
    t.progress = int(payload.get("progress") or 0)
    t.error = (payload.get("error") or "")[:255]
    t.updated_at = _now()
    await db.commit()
    if state in ("completed", "failed", "cancelled"):
        await audit(f"file.{state}", actor_type="device", actor_id=device_id, device_id=device_id,
                    session_id=t.session_id, detail={"transfer_id": t.id, "error": t.error}, db=db)
    await hub.to_session(t.session_id, {"type": "file.updated", "transfer": transfer_dict(t)})


async def cancel(db: AsyncSession, t: FileTransfer, user_id: str, ip: str | None = None) -> FileTransfer:
    if t.state not in ACTIVE_STATES:
        return t
    t.state, t.error, t.updated_at = "cancelled", "cancelled by host", _now()
    await db.commit()
    await hub.send_to_device(t.device_id, MessageType.FILE_TRANSFER_STATUS,
                             {"transfer_id": t.id, "state": "cancelled"}, session_id=t.session_id)
    await audit("file.cancelled", actor_type="user", actor_id=user_id, device_id=t.device_id, session_id=t.session_id,
                ip=ip, detail={"transfer_id": t.id}, db=db)
    await hub.to_session(t.session_id, {"type": "file.updated", "transfer": transfer_dict(t)})
    return t
