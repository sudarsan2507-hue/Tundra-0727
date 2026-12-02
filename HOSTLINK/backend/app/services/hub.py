"""In-process connection hub: authenticated device sockets and dashboard sockets.

The hub is intentionally single-process (run uvicorn with one worker); see
docs/ARCHITECTURE.md for the scaling notes.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any

from fastapi import WebSocket

from ..protocol.hlp import MessageType, ReplayGuard, encode_frame, make_body

log = logging.getLogger("hostlink.hub")


@dataclass(eq=False)
class DeviceConnection:
    ws: WebSocket
    device_id: str
    key: bytes
    ip: str
    version: str
    guard: ReplayGuard
    out_seq: int = 0
    connected_at: float = field(default_factory=time.time)
    last_rx: float = field(default_factory=time.monotonic)
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    pending_acks: dict[str, asyncio.Future] = field(default_factory=dict)
    closed: bool = False

    async def send(self, mtype: MessageType, payload: dict | None = None, *, session_id: str | None = None,
                   ack: bool = False) -> str:
        async with self._lock:
            self.out_seq += 1
            body = make_body(mtype, payload, seq=self.out_seq, session_id=session_id, ack=ack)
            fut: asyncio.Future | None = None
            if ack:
                fut = asyncio.get_running_loop().create_future()
                self.pending_acks[body["id"]] = fut
            await self.ws.send_text(encode_frame(body, self.key))
            return body["id"]

    async def send_and_wait_ack(self, mtype: MessageType, payload: dict, *, session_id: str | None = None,
                                timeout: float = 10.0) -> bool:
        msg_id = await self.send(mtype, payload, session_id=session_id, ack=True)
        fut = self.pending_acks.get(msg_id)
        if fut is None:
            return False
        try:
            await asyncio.wait_for(fut, timeout)
            return True
        except asyncio.TimeoutError:
            return False
        finally:
            self.pending_acks.pop(msg_id, None)

    def resolve_ack(self, ref: str) -> None:
        fut = self.pending_acks.get(ref)
        if fut and not fut.done():
            fut.set_result(True)

    async def close(self, code: int = 1000, reason: str = "") -> None:
        if self.closed:
            return
        self.closed = True
        try:
            await self.ws.close(code=code, reason=reason)
        except Exception:
            pass


@dataclass(eq=False)
class DashboardConnection:
    ws: WebSocket
    user_id: str
    username: str
    role: str
    sessions: set[str] = field(default_factory=set)
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def send(self, event: dict[str, Any]) -> None:
        async with self._lock:
            await self.ws.send_text(json.dumps(event, default=str))


class Hub:
    def __init__(self) -> None:
        self.devices: dict[str, DeviceConnection] = {}
        self.dashboards: set[DashboardConnection] = set()
        self.pending_commands: dict[str, asyncio.Future] = {}

    # ---- devices
    async def register_device(self, conn: DeviceConnection) -> None:
        old = self.devices.get(conn.device_id)
        self.devices[conn.device_id] = conn
        if old is not None and old is not conn:
            log.info("device %s reconnected; closing previous socket", conn.device_id)
            await old.close(4409, "replaced by newer connection")

    def unregister_device(self, conn: DeviceConnection) -> bool:
        if self.devices.get(conn.device_id) is conn:
            del self.devices[conn.device_id]
            return True
        return False

    def is_online(self, device_id: str) -> bool:
        return device_id in self.devices

    async def send_to_device(self, device_id: str, mtype: MessageType, payload: dict | None = None, *,
                             session_id: str | None = None) -> bool:
        conn = self.devices.get(device_id)
        if conn is None:
            return False
        try:
            await conn.send(mtype, payload, session_id=session_id)
            return True
        except Exception:
            log.warning("send to device %s failed", device_id, exc_info=True)
            return False

    async def disconnect_device(self, device_id: str, code: int, reason: str) -> None:
        conn = self.devices.get(device_id)
        if conn is not None:
            await conn.close(code, reason)

    # ---- dashboards
    def add_dashboard(self, conn: DashboardConnection) -> None:
        self.dashboards.add(conn)

    def remove_dashboard(self, conn: DashboardConnection) -> None:
        self.dashboards.discard(conn)

    async def broadcast(self, event: dict[str, Any]) -> None:
        for conn in list(self.dashboards):
            try:
                await conn.send(event)
            except Exception:
                self.dashboards.discard(conn)

    async def to_session(self, session_id: str, event: dict[str, Any]) -> int:
        n = 0
        for conn in list(self.dashboards):
            if session_id in conn.sessions:
                try:
                    await conn.send(event)
                    n += 1
                except Exception:
                    self.dashboards.discard(conn)
        return n

    # ---- commands
    def create_command_future(self, command_id: str) -> asyncio.Future:
        fut = asyncio.get_running_loop().create_future()
        self.pending_commands[command_id] = fut
        return fut

    def resolve_command(self, command_id: str, payload: dict) -> bool:
        fut = self.pending_commands.pop(command_id, None)
        if fut is not None and not fut.done():
            fut.set_result(payload)
            return True
        return False


hub = Hub()
