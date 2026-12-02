from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..authentication.passwords import hash_password, verify_password
from ..authentication.rbac import ROLES
from ..authentication.tokens import issue_user_token
from ..config import get_settings
from ..database.models import User
from ..database.session import get_db
from ..services.audit import audit
from .deps import CurrentUser, client_ip, current_user, require

router = APIRouter(prefix="/api/v1", tags=["auth"])

# A valid hash used to equalise timing when the user does not exist.
_DUMMY_HASH = hash_password("timing-equaliser")


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


@router.post("/auth/login")
async def login(body: LoginIn, request: Request, db: AsyncSession = Depends(get_db)):
    s = get_settings()
    ip = client_ip(request)
    if not await request.app.state.limiter.hit(f"login:{ip}", s.login_rate, s.login_window_seconds):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "too many login attempts")
    user = (await db.execute(select(User).where(User.username == body.username))).scalars().first()
    ok = verify_password(user.password_hash if user else _DUMMY_HASH, body.password)
    if not user or not ok or not user.active:
        await audit("auth.login_failed", actor_type="user", actor_id=body.username, ip=ip, db=db)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid credentials")
    token, exp = issue_user_token(user.id, user.username, user.role)
    await audit("auth.login", actor_type="user", actor_id=user.id, ip=ip, db=db)
    return {"access_token": token, "token_type": "bearer", "expires_at": exp,
            "user": {"id": user.id, "username": user.username, "role": user.role}}


@router.get("/auth/me")
async def me(user: CurrentUser = Depends(current_user)):
    return {"id": user.id, "username": user.username, "role": user.role}


class UserIn(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")
    password: str = Field(min_length=10, max_length=256)
    role: str = "viewer"


class UserPatch(BaseModel):
    role: str | None = None
    active: bool | None = None
    password: str | None = Field(default=None, min_length=10, max_length=256)


@router.get("/users")
async def list_users(_: CurrentUser = Depends(require("users.manage")), db: AsyncSession = Depends(get_db)):
    users = (await db.execute(select(User).order_by(User.created_at))).scalars().all()
    return [{"id": u.id, "username": u.username, "role": u.role, "active": u.active} for u in users]


@router.post("/users", status_code=201)
async def create_user(body: UserIn, request: Request, admin: CurrentUser = Depends(require("users.manage")),
                      db: AsyncSession = Depends(get_db)):
    if body.role not in ROLES:
        raise HTTPException(422, "invalid role")
    if (await db.execute(select(User).where(User.username == body.username))).scalars().first():
        raise HTTPException(409, "username taken")
    u = User(username=body.username, password_hash=hash_password(body.password), role=body.role)
    db.add(u)
    await db.commit()
    await audit("user.created", actor_type="user", actor_id=admin.id, ip=client_ip(request),
                detail={"user": u.username, "role": u.role}, db=db)
    return {"id": u.id, "username": u.username, "role": u.role, "active": u.active}


@router.patch("/users/{user_id}")
async def patch_user(user_id: str, body: UserPatch, request: Request,
                     admin: CurrentUser = Depends(require("users.manage")), db: AsyncSession = Depends(get_db)):
    u = await db.get(User, user_id)
    if u is None:
        raise HTTPException(404, "user not found")
    if body.role is not None:
        if body.role not in ROLES:
            raise HTTPException(422, "invalid role")
        u.role = body.role
    if body.active is not None:
        u.active = body.active
    if body.password:
        u.password_hash = hash_password(body.password)
    await db.commit()
    await audit("user.updated", actor_type="user", actor_id=admin.id, ip=client_ip(request),
                detail={"user": u.username, "role": u.role, "active": u.active}, db=db)
    return {"id": u.id, "username": u.username, "role": u.role, "active": u.active}
