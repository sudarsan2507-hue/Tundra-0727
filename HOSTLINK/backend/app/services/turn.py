"""ICE server configuration, including time-limited TURN credentials.

Two ways to configure TURN:
* own coturn with the "TURN REST API" scheme (use-auth-secret / static-auth-secret):
  username = "<expiry unix ts>:<label>", credential = base64(HMAC-SHA1(secret, username));
* a hosted TURN service that gives a fixed username/password (HOSTLINK_TURN_USERNAME / _PASSWORD),
  for hosts such as Render that cannot run coturn themselves.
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
    elif turn and s.turn_username and s.turn_password:
        servers.append({"urls": turn, "username": s.turn_username, "credential": s.turn_password})
    return servers
