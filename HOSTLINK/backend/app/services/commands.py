"""Remote command dispatch (COMMAND_REQUEST -> COMMAND_RESPONSE)."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from ..config import get_settings
from ..database.models import CommandRecord, RemoteSession
from ..protocol.hlp import ALLOWED_COMMANDS, CommandRequestIn, MessageType
from .audit import audit
from .hub import hub
from .serializers import command_dict
from .sessions import SessionError

log = logging.getLogger("hostlink.commands")


async def run_command(db: AsyncSession, sess: RemoteSession, user_id: str, req: CommandRequestIn,
                      ip: str | None = None) -> CommandRecord:
    capability = ALLOWED_COMMANDS[req.command]
    if not (sess.granted or {}).get(capability):
        raise SessionError(403, f"device owner did not grant '{capability}'")
    rec = CommandRecord(session_id=sess.id, device_id=sess.device_id, user_id=user_id, command=req.command, args=req.args)
    db.add(rec)
    await db.commit()
    fut = hub.create_command_future(rec.id)
    sent = await hub.send_to_device(sess.device_id, MessageType.COMMAND_REQUEST,
                                    {"command_id": rec.id, "command": req.command, "args": req.args}, session_id=sess.id)
    if not sent:
        hub.pending_commands.pop(rec.id, None)
        rec.status, rec.result = "error", {"error": "device offline"}
    else:
        try:
            resp = await asyncio.wait_for(fut, get_settings().command_timeout_seconds)
            rec.status = "ok" if resp.get("ok") else "error"
            rec.result = resp.get("result") or {}
            if resp.get("error"):
                rec.result = {**rec.result, "error": resp["error"]}
        except asyncio.TimeoutError:
            hub.pending_commands.pop(rec.id, None)
            rec.status, rec.result = "timeout", {"error": "device did not respond in time"}
    rec.completed_at = datetime.now(timezone.utc)
    await db.commit()
    await audit("command.executed", actor_type="user", actor_id=user_id, device_id=sess.device_id, session_id=sess.id,
                ip=ip, detail={"command": req.command, "args": req.args, "status": rec.status}, db=db)
    await hub.to_session(sess.id, {"type": "command.result", "command": command_dict(rec)})
    return rec
