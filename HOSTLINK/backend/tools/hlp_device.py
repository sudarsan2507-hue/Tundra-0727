"""Reference HLP v1 device client in Python.

Used by the automated tests and as a command-line *device simulator* to test the
server (and cross-network connectivity) without an Android phone:

    python -m tools.hlp_device pair  --server https://host.example.com --token <pairing token> --state sim.json
    python -m tools.hlp_device run   --state sim.json --auto-accept

The simulator auto-accepts sessions only when --auto-accept is given; it never
captures anything from the machine it runs on (it returns synthetic data).
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import json
import logging
import secrets
import ssl
import sys
from pathlib import Path
from typing import Any, Awaitable, Callable

import httpx
import websockets

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.authentication.device_crypto import auth_proof, derive_message_key, server_proof  # noqa: E402
from app.protocol.hlp import MessageType, decode_frame, encode_frame, make_body  # noqa: E402

log = logging.getLogger("hlp-device")

Handler = Callable[["HlpDevice", dict], Awaitable[None]]


class AuthError(Exception):
    pass


class HlpDevice:
    def __init__(self, ws_url: str, device_id: str, secret: bytes, ssl_ctx: ssl.SSLContext | None = None):
        self.ws_url, self.device_id, self.secret, self.ssl_ctx = ws_url, device_id, secret, ssl_ctx
        self.ws = None
        self.key: bytes | None = None
        self.seq = 0
        self.inbox: asyncio.Queue[dict] = asyncio.Queue()
        self.auth_info: dict = {}

    def _next(self) -> int:
        self.seq += 1
        return self.seq

    async def connect(self) -> dict:
        kwargs = {"ssl": self.ssl_ctx} if self.ws_url.startswith("wss") else {}
        self.ws = await websockets.connect(self.ws_url, max_size=2**20, **kwargs)
        cn = secrets.token_hex(16)
        await self.ws.send(encode_frame(make_body(MessageType.DEVICE_AUTH, {
            "stage": "hello", "device_id": self.device_id, "client_nonce": cn, "versions": ["1.0"],
            "app_version": "sim-1.0"}, seq=self._next()), None))
        ch = decode_frame(await self.ws.recv(), None)
        if ch.type == MessageType.ERROR:
            raise AuthError(ch.payload.get("code"))
        sn, version = ch.payload["server_nonce"], ch.payload["version"]
        await self.ws.send(encode_frame(make_body(MessageType.DEVICE_AUTH, {
            "stage": "response", "proof": auth_proof(self.secret, version, self.device_id, cn, sn)}, seq=self._next()), None))
        key = derive_message_key(self.secret, cn, sn)
        raw = await self.ws.recv()
        try:
            ok = decode_frame(raw, key)
        except Exception:
            err = decode_frame(raw, None)
            raise AuthError(err.payload.get("code"))
        if ok.payload.get("server_proof") != server_proof(self.secret, version, self.device_id, cn, sn):
            raise AuthError("server proof mismatch")
        self.key = key
        self.auth_info = ok.payload
        return ok.payload

    async def send(self, mtype: MessageType, payload: dict | None = None, session_id: str | None = None,
                   ack: bool = False, raw_body: dict | None = None) -> dict:
        body = raw_body or make_body(mtype, payload, seq=self._next(), session_id=session_id, ack=ack)
        await self.ws.send(encode_frame(body, self.key))
        return body

    async def recv(self, timeout: float = 5.0) -> dict:
        raw = await asyncio.wait_for(self.ws.recv(), timeout)
        b = decode_frame(raw, self.key)
        return b.model_dump(mode="json")

    async def recv_type(self, mtype: MessageType, timeout: float = 5.0) -> dict:
        end = asyncio.get_running_loop().time() + timeout
        while True:
            left = end - asyncio.get_running_loop().time()
            if left <= 0:
                raise asyncio.TimeoutError(mtype)
            m = await self.recv(left)
            if m["type"] == mtype.value:
                return m
            await self.inbox.put(m)

    async def close(self) -> None:
        if self.ws is not None:
            await self.ws.close()


def synthetic_status() -> dict:
    return {"battery_percent": 77, "charging": False, "android_version": "sim", "sdk_int": 0, "model": "Simulator",
            "manufacturer": "HOSTLINK", "network": {"type": "wifi", "validated": True},
            "storage": {"total_bytes": 64 * 2**30, "free_bytes": 20 * 2**30},
            "capabilities": {"screen": False, "remote_input": False, "device_info": True, "apps": True, "files": True}}


async def run_simulator(state: dict, auto_accept: bool) -> None:
    backoff = 1
    while True:
        dev = HlpDevice(state["ws_url"], state["device_id"], base64.b64decode(state["device_secret"]))
        try:
            info = await dev.connect()
            log.info("authenticated; heartbeat every %ss", info["heartbeat_interval"])
            backoff = 1
            await dev.send(MessageType.DEVICE_STATUS, synthetic_status())

            async def heartbeat():
                while True:
                    await asyncio.sleep(info["heartbeat_interval"])
                    await dev.send(MessageType.DEVICE_HEARTBEAT, {"battery_percent": 77})

            hb = asyncio.create_task(heartbeat())
            try:
                while True:
                    m = await dev.recv(timeout=info["heartbeat_interval"] * 3)
                    await handle_sim(dev, m, auto_accept)
            finally:
                hb.cancel()
        except AuthError as e:
            log.error("auth failed: %s", e)
            return
        except Exception as e:
            log.warning("connection lost (%s); reconnecting in %ss", e, backoff)
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 60)


async def handle_sim(dev: HlpDevice, m: dict, auto_accept: bool) -> None:
    t, sid, p = m["type"], m.get("session_id"), m.get("payload") or {}
    log.info("<- %s %s", t, json.dumps(p)[:200])
    if m.get("ack"):
        await dev.send(MessageType.ACK, {"ref": m["id"]})
    if t == "SESSION_REQUEST":
        if auto_accept:
            await dev.send(MessageType.SESSION_ACCEPT, {"granted": {"device_info": True, "apps": True, "files": True,
                                                                    "screen": False, "remote_input": False}}, session_id=sid)
        else:
            await dev.send(MessageType.SESSION_REJECT, {"reason": "simulator started without --auto-accept"}, session_id=sid)
    elif t == "COMMAND_REQUEST":
        cmd = p["command"]
        if cmd in ("device.info", "storage.info", "network.diagnostics"):
            res = {"ok": True, "result": synthetic_status()}
        elif cmd == "apps.list":
            res = {"ok": True, "result": {"apps": [{"package": "com.example.notes", "label": "Notes", "version": "1.0"}]}}
        else:
            res = {"ok": False, "error": f"{cmd} not supported by simulator"}
        await dev.send(MessageType.COMMAND_RESPONSE, {"command_id": p["command_id"], **res}, session_id=sid)
    elif t in ("SCREEN_STREAM_START", "REMOTE_INPUT"):
        await dev.send(MessageType.ERROR, {"code": "NOT_PERMITTED", "message": "simulator has no screen"}, session_id=sid)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    pr = sub.add_parser("pair")
    pr.add_argument("--server", required=True)
    pr.add_argument("--token", required=True)
    pr.add_argument("--state", default="sim-device.json")
    pr.add_argument("--name", default="Simulator")
    rn = sub.add_parser("run")
    rn.add_argument("--state", default="sim-device.json")
    rn.add_argument("--auto-accept", action="store_true")
    a = ap.parse_args()
    if a.cmd == "pair":
        r = httpx.post(a.server.rstrip("/") + "/api/v1/devices/register", json={
            "type": "DEVICE_REGISTER", "pairing_token": a.token, "name": a.name, "model": "Simulator",
            "manufacturer": "HOSTLINK", "android_version": "sim", "sdk_int": 0, "app_version": "sim-1.0"}, timeout=20)
        r.raise_for_status()
        Path(a.state).write_text(json.dumps(r.json()))
        Path(a.state).chmod(0o600)
        print(f"paired as {r.json()['device_id']}; credentials saved to {a.state}")
    else:
        asyncio.run(run_simulator(json.loads(Path(a.state).read_text()), a.auto_accept))


if __name__ == "__main__":
    main()
