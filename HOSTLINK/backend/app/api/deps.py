"""Shared API dependencies: auth, RBAC, rate limiting, client IP."""
from __future__ import annotations

from dataclasses import dataclass

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from ..authentication.rbac import has_permission
from ..authentication.tokens import decode_user_token
from ..config import get_settings
from ..database.models import User
from ..database.session import get_db
from ..services.sessions import SessionError

bearer = HTTPBearer(auto_error=False)


@dataclass
class CurrentUser:
    id: str
    username: str
    role: str


def client_ip(request: Request) -> str:
    # Behind the reverse proxy (Caddy) the real client is the first X-Forwarded-For entry.
    xff = request.headers.get("x-forwarded-for") if get_settings().trust_proxy_headers else None
    if xff:
        return xff.split(",")[0].strip()[:64]
    return request.client.host if request.client else "unknown"


async def rate_limit(request: Request) -> None:
    s = get_settings()
    limiter = request.app.state.limiter
    if not await limiter.hit(f"api:{client_ip(request)}", s.api_rate, s.api_window_seconds):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "rate limit exceeded")


async def user_from_token(token: str, db: AsyncSession) -> CurrentUser:
    try:
        data = decode_user_token(token)
    except jwt.PyJWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid or expired token")
    user = await db.get(User, data["sub"])
    if user is None or not user.active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "user disabled")
    return CurrentUser(id=user.id, username=user.username, role=user.role)


async def current_user(creds: HTTPAuthorizationCredentials | None = Depends(bearer),
                       db: AsyncSession = Depends(get_db)) -> CurrentUser:
    if creds is None or creds.scheme.lower() != "bearer":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "missing bearer token")
    return await user_from_token(creds.credentials, db)


def require(permission: str):
    async def checker(user: CurrentUser = Depends(current_user)) -> CurrentUser:
        if not has_permission(user.role, permission):
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"role '{user.role}' lacks '{permission}'")
        return user

    return checker


def raise_session_error(e: SessionError):
    raise HTTPException(e.status, e.message)
