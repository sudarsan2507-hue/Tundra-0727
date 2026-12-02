"""Sessions, commands, file-transfer coordination."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..authentication.rbac import has_permission
from ..database.models import CommandRecord, Device, FileTransfer, RemoteSession
from ..database.session import get_db
from ..protocol.hlp import CommandRequestIn
from ..services import commands as command_service
from ..services import files as file_service
from ..services.serializers import command_dict, session_dict, transfer_dict
from ..services.sessions import SessionError, end_session, request_session, require_active
from ..services.turn import ice_servers
from .deps import CurrentUser, client_ip, rate_limit, require

router = APIRouter(prefix="/api/v1", tags=["sessions"])
user_router = APIRouter(dependencies=[Depends(rate_limit)])


def _err(e: SessionError):
    return HTTPException(e.status, e.message)


def _can_drive(user: CurrentUser, sess: RemoteSession) -> None:
    """Operators may only drive sessions they started; admins may drive any."""
    if user.role != "admin" and sess.user_id != user.id:
        raise HTTPException(403, "session belongs to another user")


class SessionIn(BaseModel):
    device_id: str = Field(min_length=36, max_length=36)
    capabilities: list[str] | None = None


@user_router.post("/sessions", status_code=201)
async def create_session(body: SessionIn, request: Request, user: CurrentUser = Depends(require("sessions.control")),
                         db: AsyncSession = Depends(get_db)):
    d = await db.get(Device, body.device_id)
    if d is None or d.status != "paired":
        raise HTTPException(404, "device not found or revoked")
    try:
        sess = await request_session(db, d.id, user.id, user.username, body.capabilities, ip=client_ip(request))
    except SessionError as e:
        raise _err(e)
    return session_dict(sess)


@user_router.get("/sessions")
async def list_sessions(device_id: str | None = None, state: str | None = None, limit: int = 50,
                        _: CurrentUser = Depends(require("sessions.read")), db: AsyncSession = Depends(get_db)):
    q = select(RemoteSession).order_by(RemoteSession.requested_at.desc()).limit(max(1, min(limit, 200)))
    if device_id:
        q = q.where(RemoteSession.device_id == device_id)
    if state:
        q = q.where(RemoteSession.state == state)
    return [session_dict(s) for s in (await db.execute(q)).scalars().all()]


@user_router.get("/sessions/{session_id}")
async def get_session(session_id: str, _: CurrentUser = Depends(require("sessions.read")), db: AsyncSession = Depends(get_db)):
    sess = await db.get(RemoteSession, session_id)
    if sess is None:
        raise HTTPException(404, "session not found")
    return session_dict(sess)


@user_router.post("/sessions/{session_id}/end")
async def end(session_id: str, request: Request, user: CurrentUser = Depends(require("sessions.control")),
              db: AsyncSession = Depends(get_db)):
    sess = await db.get(RemoteSession, session_id)
    if sess is None:
        raise HTTPException(404, "session not found")
    _can_drive(user, sess)
    await end_session(db, sess, by="host", reason="ended by host", actor_id=user.id, ip=client_ip(request))
    return session_dict(sess)


@user_router.post("/sessions/{session_id}/commands")
async def send_command(session_id: str, body: dict, request: Request,
                       user: CurrentUser = Depends(require("commands.send")), db: AsyncSession = Depends(get_db)):
    try:
        req = CommandRequestIn.model_validate(body)
    except ValidationError as e:
        raise HTTPException(422, e.errors()[0]["msg"])
    try:
        sess = await require_active(db, session_id)
        _can_drive(user, sess)
        rec = await command_service.run_command(db, sess, user.id, req, ip=client_ip(request))
    except SessionError as e:
        raise _err(e)
    return command_dict(rec)


@user_router.get("/sessions/{session_id}/commands")
async def list_commands(session_id: str, _: CurrentUser = Depends(require("sessions.read")), db: AsyncSession = Depends(get_db)):
    q = select(CommandRecord).where(CommandRecord.session_id == session_id).order_by(CommandRecord.created_at.desc())
    return [command_dict(c) for c in (await db.execute(q)).scalars().all()]


async def _upload_chunks(upload: UploadFile):
    while True:
        chunk = await upload.read(256 * 1024)
        if not chunk:
            break
        yield chunk


@user_router.post("/sessions/{session_id}/files/to-device", status_code=201)
async def send_file(session_id: str, request: Request, file: UploadFile,
                    user: CurrentUser = Depends(require("files.transfer")), db: AsyncSession = Depends(get_db)):
    try:
        sess = await require_active(db, session_id, "files")
        _can_drive(user, sess)
        t = await file_service.create_to_device(db, sess, user.id, file.filename or "file", _upload_chunks(file),
                                                ip=client_ip(request))
    except SessionError as e:
        raise _err(e)
    return transfer_dict(t)


@user_router.post("/sessions/{session_id}/files/from-device", status_code=201)
async def request_file(session_id: str, request: Request, note: str = Form(default=""),
                       user: CurrentUser = Depends(require("files.transfer")), db: AsyncSession = Depends(get_db)):
    try:
        sess = await require_active(db, session_id, "files")
        _can_drive(user, sess)
        t = await file_service.create_from_device(db, sess, user.id, note, ip=client_ip(request))
    except SessionError as e:
        raise _err(e)
    return transfer_dict(t)


@user_router.get("/sessions/{session_id}/files")
async def list_files(session_id: str, _: CurrentUser = Depends(require("sessions.read")), db: AsyncSession = Depends(get_db)):
    q = select(FileTransfer).where(FileTransfer.session_id == session_id).order_by(FileTransfer.created_at.desc())
    return [transfer_dict(t) for t in (await db.execute(q)).scalars().all()]


@user_router.get("/files/{transfer_id}/download")
async def download(transfer_id: str, user: CurrentUser = Depends(require("files.transfer")), db: AsyncSession = Depends(get_db)):
    t = await db.get(FileTransfer, transfer_id)
    if t is None or t.state != "completed" or t.direction != "from_device" or not t.storage_path:
        raise HTTPException(404, "file not available")
    return FileResponse(t.storage_path, filename=t.filename, media_type="application/octet-stream",
                        headers={"X-Content-SHA256": t.sha256})


@user_router.post("/files/{transfer_id}/cancel")
async def cancel(transfer_id: str, request: Request, user: CurrentUser = Depends(require("files.transfer")),
                 db: AsyncSession = Depends(get_db)):
    t = await db.get(FileTransfer, transfer_id)
    if t is None:
        raise HTTPException(404, "transfer not found")
    await file_service.cancel(db, t, user.id, ip=client_ip(request))
    return transfer_dict(t)


@user_router.get("/webrtc/ice-servers")
async def get_ice(user: CurrentUser = Depends(require("sessions.read"))):
    return {"ice_servers": ice_servers(f"user-{user.id[:8]}")}


# ---------------------------------------------------------------- device-side transfer endpoints
device_router = APIRouter()


@device_router.get("/transfers/{transfer_id}/content")
async def device_download(transfer_id: str, request: Request, x_transfer_token: str | None = Header(default=None),
                          db: AsyncSession = Depends(get_db)):
    if not await request.app.state.limiter.hit(f"xfer:{client_ip(request)}", 60, 60):
        raise HTTPException(429, "rate limit exceeded")
    try:
        t = await file_service.check_device_token(db, transfer_id, x_transfer_token, "to_device")
    except SessionError as e:
        raise _err(e)
    if t.state not in ("ready", "transferring") or not t.storage_path:
        raise HTTPException(409, "file not ready")
    return FileResponse(t.storage_path, filename=t.filename, media_type="application/octet-stream",
                        headers={"X-Content-SHA256": t.sha256})


@device_router.put("/transfers/{transfer_id}/content")
async def device_upload(transfer_id: str, request: Request, x_transfer_token: str | None = Header(default=None),
                        x_content_sha256: str = Header(default=""), x_filename: str = Header(default="upload.bin"),
                        db: AsyncSession = Depends(get_db)):
    if not await request.app.state.limiter.hit(f"xfer:{client_ip(request)}", 60, 60):
        raise HTTPException(429, "rate limit exceeded")
    try:
        t = await file_service.check_device_token(db, transfer_id, x_transfer_token, "from_device")
        from urllib.parse import unquote

        t = await file_service.receive_from_device(db, t, unquote(x_filename), x_content_sha256, request.stream(),
                                                   ip=client_ip(request))
    except SessionError as e:
        raise _err(e)
    return {"state": t.state, "sha256": t.sha256, "size": t.size}


router.include_router(user_router)
router.include_router(device_router)
