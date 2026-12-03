"""HOSTLINK backend entry point."""
from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import select

from .api import auth, devices, health, sessions, ws_dashboard, ws_device
from .authentication.passwords import hash_password
from .config import get_settings
from .database import session as dbs
from .database.models import User
from .logging_setup import setup_logging
from .services.ratelimit import RateLimiter
from .services.sessions import sweeper

log = logging.getLogger("hostlink")


async def bootstrap_admin() -> None:
    s = get_settings()
    if not (s.bootstrap_admin_user and s.bootstrap_admin_password):
        return
    async with dbs.session_factory()() as db:
        if (await db.execute(select(User).where(User.username == s.bootstrap_admin_user))).scalars().first():
            return
        db.add(User(username=s.bootstrap_admin_user, password_hash=hash_password(s.bootstrap_admin_password), role="admin"))
        await db.commit()
        log.info("bootstrap admin '%s' created", s.bootstrap_admin_user)


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    setup_logging(s.log_level, s.log_json)
    if s.is_production:
        if not s.data_key or len(s.jwt_secret) < 32:
            raise RuntimeError("production requires HOSTLINK_DATA_KEY and HOSTLINK_JWT_SECRET (>=32 chars)")
        if not s.public_url.startswith("https://"):
            raise RuntimeError("production requires an https:// HOSTLINK_PUBLIC_URL")
    from .authentication.device_crypto import encrypt_secret
    encrypt_secret(b"startup-check")  # fail at start-up, not at the first pairing, if the data key is unusable
    dbs.init_engine(s.database_url)
    await dbs.create_all()
    await bootstrap_admin()
    app.state.limiter = RateLimiter(s.redis_url)
    stop = asyncio.Event()
    task = asyncio.create_task(sweeper(stop))
    log.info("HOSTLINK backend started (env=%s, public_url=%s)", s.env, s.public_url)
    try:
        yield
    finally:
        stop.set()
        await task
        await dbs.dispose()


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(title="HOSTLINK", version="1.0.0", lifespan=lifespan,
                  docs_url=None if s.is_production else "/docs", redoc_url=None)
    app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in s.cors_origins.split(",") if o.strip()],
                       allow_credentials=False, allow_methods=["*"], allow_headers=["*"],
                       expose_headers=["X-Content-SHA256", "Content-Disposition"])

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        resp = await call_next(request)
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "no-referrer")
        return resp

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):
        log.exception("unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse({"detail": "internal server error"}, status_code=500)

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(devices.router)
    app.include_router(sessions.router)
    app.include_router(ws_device.router)
    app.include_router(ws_dashboard.router)
    if s.dashboard_dir:
        mount_dashboard(app, Path(s.dashboard_dir))
    return app


def mount_dashboard(app: FastAPI, root: Path) -> None:
    """Serve the built React dashboard; unknown paths fall back to index.html (client-side routes)."""
    root = root.resolve()
    index = root / "index.html"
    if not index.is_file():
        log.warning("dashboard_dir %s has no index.html; dashboard not served", root)
        return

    @app.get("/{path:path}", include_in_schema=False)
    async def dashboard(path: str):
        if path.startswith(("api/", "ws/")):
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        f = (root / path).resolve()
        if path and f.is_file() and f.is_relative_to(root):
            return FileResponse(f)
        return FileResponse(index)


app = create_app()
