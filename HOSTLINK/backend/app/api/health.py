from __future__ import annotations

import time

from fastapi import APIRouter
from fastapi.responses import PlainTextResponse
from sqlalchemy import text

from ..database.session import session_factory
from ..protocol.hlp import PROTOCOL_VERSION
from ..services.hub import hub

router = APIRouter(tags=["health"])
STARTED = time.time()


@router.get("/healthz")
async def healthz():
    return {"status": "ok", "protocol": PROTOCOL_VERSION, "uptime_s": int(time.time() - STARTED)}


@router.get("/readyz")
async def readyz():
    async with session_factory()() as db:
        await db.execute(text("SELECT 1"))
    return {"status": "ready"}


@router.get("/metrics", response_class=PlainTextResponse)
async def metrics():
    """Prometheus text format (scrape it from inside the private network only)."""
    lines = [
        "# TYPE hostlink_devices_online gauge",
        f"hostlink_devices_online {len(hub.devices)}",
        "# TYPE hostlink_dashboards_connected gauge",
        f"hostlink_dashboards_connected {len(hub.dashboards)}",
        "# TYPE hostlink_pending_commands gauge",
        f"hostlink_pending_commands {len(hub.pending_commands)}",
        "# TYPE hostlink_uptime_seconds counter",
        f"hostlink_uptime_seconds {int(time.time() - STARTED)}",
    ]
    return "\n".join(lines) + "\n"
