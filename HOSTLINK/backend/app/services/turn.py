"""ICE server configuration, including time-limited TURN credentials.

Uses the coturn "TURN REST API" scheme (use-auth-secret / static-auth-secret):
username = "<expiry unix ts>:<label>", credential = base64(HMAC-SHA1(secret, username)).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import time

from ..config import get_settings


def ice_servers(label: str) -> list[dict]:
    s = get_settings()
    servers: list[dict] = []
    stun = [u.strip() for u in s.stun_urls.split(",") if u.strip()]
    if stun:
        servers.append({"urls": stun})
    turn = [u.strip() for u in s.turn_urls.split(",") if u.strip()]
    if turn and s.turn_secret:
        username = f"{int(time.time()) + s.turn_ttl_seconds}:{label}"
        cred = base64.b64encode(hmac.new(s.turn_secret.encode(), username.encode(), hashlib.sha1).digest()).decode()
        servers.append({"urls": turn, "username": username, "credential": cred})
    return servers
