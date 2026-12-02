"""Audit logging (DB + application log)."""
from __future__ import annotations

import logging
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ..database.models import AuditLog
from ..database.session import session_factory

log = logging.getLogger("hostlink.audit")


async def audit(action: str, *, actor_type: str, actor_id: str = "", device_id: str | None = None,
                session_id: str | None = None, ip: str | None = None, detail: dict[str, Any] | None = None,
                db: AsyncSession | None = None) -> None:
    entry = AuditLog(action=action, actor_type=actor_type, actor_id=actor_id, device_id=device_id,
                     session_id=session_id, ip=ip, detail=detail or {})
    log.info("%s actor=%s:%s device=%s session=%s %s", action, actor_type, actor_id, device_id, session_id, detail or "")
    if db is not None:
        db.add(entry)
        await db.commit()
        return
    async with session_factory()() as s:
        s.add(entry)
        await s.commit()
