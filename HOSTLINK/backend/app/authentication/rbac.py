"""Role-based authorization."""
from __future__ import annotations

ROLES = ("viewer", "operator", "admin")

# permission -> minimum role
PERMISSIONS: dict[str, str] = {
    "devices.read": "viewer",
    "audit.read": "viewer",
    "sessions.read": "viewer",
    "sessions.control": "operator",
    "commands.send": "operator",
    "files.transfer": "operator",
    "devices.pair": "admin",
    "devices.revoke": "admin",
    "devices.edit": "admin",
    "users.manage": "admin",
}


def role_rank(role: str) -> int:
    try:
        return ROLES.index(role)
    except ValueError:
        return -1


def has_permission(role: str, permission: str) -> bool:
    need = PERMISSIONS.get(permission)
    if need is None:
        return False
    return role_rank(role) >= role_rank(need)
