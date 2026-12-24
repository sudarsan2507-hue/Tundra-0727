"""HOSTLINK Protocol (HLP) v1, device side: frames, challenge/response auth, per-message MACs.

Self-contained (standard library + websockets) so the laptop program stays small.
Must match backend/app/protocol/hlp.py and backend/app/authentication/device_crypto.py;
tests/test_protocol.py checks this against the server's own code.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import secrets
import ssl
import time
import uuid

import websockets

PROTOCOL_VERSION = "1.0"


class AuthError(Exception):
    """The server refused this computer (revoked, unknown, or bad secret)."""


def _hmac_hex(key: bytes, msg: str) -> str:
    return hmac.new(key, msg.encode(), hashlib.sha256).hexdigest()


def auth_proof(secret: bytes, version: str, device_id: str, cn: str, sn: str) -> str:
    return _hmac_hex(secret, f"HLP-AUTH|{version}|{device_id}|{cn}|{sn}")


def server_proof(secret: bytes, version: str, device_id: str, cn: str, sn: str) -> str:
    return _hmac_hex(secret, f"HLP-SERVER|{version}|{device_id}|{cn}|{sn}")


def derive_message_key(secret: bytes, cn: str, sn: str) -> bytes:
    """HKDF-SHA256 (RFC 5869), 32 bytes, salt = server_nonce + client_nonce."""
    prk = hmac.new((sn + cn).encode(), secret, hashlib.sha256).digest()
    return hmac.new(prk, b"HLP-v1 message key" + b"\x01", hashlib.sha256).digest()


def make_body(mtype: str, payload: dict | None, seq: int, session_id: str | None = None, ack: bool = False) -> dict:
    return {"id": str(uuid.uuid4()), "type": mtype, "ts": int(time.time() * 1000), "seq": seq,
            "session_id": session_id, "ack": ack, "payload": payload or {}}


def encode_frame(body: dict, key: bytes | None) -> str:
    body_s = json.dumps(body, separators=(",", ":"))
    frame = {"hlp": PROTOCOL_VERSION, "body": body_s}
    if key is not None:
        frame["mac"] = _hmac_hex(key, body_s)
    return json.dumps(frame, separators=(",", ":"))


def decode_frame(raw: str, key: bytes | None) -> dict:
    frame = json.loads(raw)
    if frame.get("hlp") != PROTOCOL_VERSION or not isinstance(frame.get("body"), str):
        raise ValueError("bad frame")
    body_s = frame["body"]
    if key is not None and not hmac.compare_digest(_hmac_hex(key, body_s), str(frame.get("mac", ""))):
        raise ValueError("bad message authentication code")
    return json.loads(body_s)


class Connection:
    """One authenticated WebSocket connection to the HOSTLINK server."""

    def __init__(self, ws_url: str, device_id: str, secret: bytes, app_version: str):
        self.ws_url, self.device_id, self.secret, self.app_version = ws_url, device_id, secret, app_version
        self.ws = None
        self.key: bytes | None = None
        self.seq = 0
        self.info: dict = {}
        self._lock = asyncio.Lock()

    def _next(self) -> int:
        self.seq += 1
        return self.seq

    @staticmethod
    def _tls_context() -> ssl.SSLContext:
        ctx = ssl.create_default_context()
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2  # never fall back to TLS 1.0 or 1.1
        return ctx

    async def connect(self) -> dict:
        kw = {"ssl": self._tls_context()} if self.ws_url.startswith("wss") else {}
        self.ws = await websockets.connect(self.ws_url, max_size=2**20, open_timeout=20, ping_interval=20, **kw)
        cn = secrets.token_hex(16)
        await self.ws.send(encode_frame(make_body("DEVICE_AUTH", {
            "stage": "hello", "device_id": self.device_id, "client_nonce": cn, "versions": [PROTOCOL_VERSION],
            "app_version": self.app_version}, self._next()), None))
        ch = decode_frame(await asyncio.wait_for(self.ws.recv(), 20), None)
        if ch["type"] == "ERROR":
            raise AuthError(ch["payload"].get("code", "refused"))
        sn, version = ch["payload"]["server_nonce"], ch["payload"]["version"]
        await self.ws.send(encode_frame(make_body("DEVICE_AUTH", {
            "stage": "response", "proof": auth_proof(self.secret, version, self.device_id, cn, sn)}, self._next()), None))
        key = derive_message_key(self.secret, cn, sn)
        raw = await asyncio.wait_for(self.ws.recv(), 20)
        try:
            ok = decode_frame(raw, key)
        except ValueError:
            raise AuthError(decode_frame(raw, None)["payload"].get("code", "AUTH_FAILED"))
        if ok["payload"].get("server_proof") != server_proof(self.secret, version, self.device_id, cn, sn):
            raise AuthError("server proof mismatch")
        self.key, self.info = key, ok["payload"]
        return self.info

    async def send(self, mtype: str, payload: dict | None = None, session_id: str | None = None) -> None:
        async with self._lock:  # seq numbers must reach the server in order
            await self.ws.send(encode_frame(make_body(mtype, payload, self._next(), session_id), self.key))

    async def recv(self, timeout: float) -> dict:
        return decode_frame(await asyncio.wait_for(self.ws.recv(), timeout), self.key)

    async def close(self) -> None:
        if self.ws is not None:
            await self.ws.close()
