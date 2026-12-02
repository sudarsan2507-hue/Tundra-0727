"""ORM -> JSON-friendly dicts for API responses and dashboard events."""
from __future__ import annotations

from ..database.models import AuditLog, CommandRecord, Device, FileTransfer, RemoteSession
from .hub import hub


def iso(dt):
    return dt.isoformat() if dt else None


def device_dict(d: Device) -> dict:
    st = d.last_status or {}
    return {
        "id": d.id,
        "name": d.name,
        "model": d.model,
        "manufacturer": d.manufacturer,
        "android_version": d.android_version,
        "sdk_int": d.sdk_int,
        "app_version": d.app_version,
        "status": d.status,
        "online": hub.is_online(d.id),
        "last_seen": iso(d.last_seen),
        "last_ip": d.last_ip,
        "battery_percent": st.get("battery_percent"),
        "charging": st.get("charging"),
        "network": st.get("network"),
        "storage": st.get("storage"),
        "capabilities": d.capabilities or {},
        "created_at": iso(d.created_at),
        "revoked_at": iso(d.revoked_at),
    }


def session_dict(s: RemoteSession) -> dict:
    return {
        "id": s.id,
        "device_id": s.device_id,
        "user_id": s.user_id,
        "state": s.state,
        "reason": s.reason,
        "requested_at": iso(s.requested_at),
        "started_at": iso(s.started_at),
        "ended_at": iso(s.ended_at),
        "expires_at": iso(s.expires_at),
        "ended_by": s.ended_by,
        "granted": s.granted or {},
    }


def command_dict(c: CommandRecord) -> dict:
    return {
        "id": c.id, "session_id": c.session_id, "device_id": c.device_id, "command": c.command, "args": c.args,
        "status": c.status, "result": c.result, "created_at": iso(c.created_at), "completed_at": iso(c.completed_at),
    }


def transfer_dict(t: FileTransfer) -> dict:
    return {
        "id": t.id, "session_id": t.session_id, "device_id": t.device_id, "direction": t.direction,
        "filename": t.filename, "size": t.size, "sha256": t.sha256, "state": t.state, "progress": t.progress,
        "error": t.error, "created_at": iso(t.created_at), "updated_at": iso(t.updated_at),
    }


def audit_dict(a: AuditLog) -> dict:
    return {
        "id": a.id, "ts": iso(a.ts), "actor_type": a.actor_type, "actor_id": a.actor_id, "action": a.action,
        "device_id": a.device_id, "session_id": a.session_id, "ip": a.ip, "detail": a.detail,
    }
