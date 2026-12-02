"""Admin JWTs (HS256 via PyJWT) and opaque random tokens."""
from __future__ import annotations

import hashlib
import secrets
import time
import uuid

import jwt

from ..config import get_settings

ALGO = "HS256"


def issue_user_token(user_id: str, username: str, role: str) -> tuple[str, int]:
    s = get_settings()
    now = int(time.time())
    exp = now + s.jwt_ttl_minutes * 60
    payload = {"sub": user_id, "name": username, "role": role, "iat": now, "exp": exp, "jti": str(uuid.uuid4()), "typ": "user"}
    return jwt.encode(payload, s.jwt_secret, algorithm=ALGO), exp


def decode_user_token(token: str) -> dict:
    s = get_settings()
    data = jwt.decode(token, s.jwt_secret, algorithms=[ALGO], options={"require": ["exp", "sub", "role"]})
    if data.get("typ") != "user":
        raise jwt.InvalidTokenError("wrong token type")
    return data


def random_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()
