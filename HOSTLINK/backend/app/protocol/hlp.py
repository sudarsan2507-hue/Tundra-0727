"""HOSTLINK Protocol (HLP) v1.

Wire frame (one WebSocket text message):

    {"hlp": "1.0", "body": "<JSON string>", "mac": "<hex HMAC-SHA256 of body>"}

`body` is itself a JSON document:

    {"id": "<uuid>", "type": "<MessageType>", "ts": <unix ms>, "seq": <int>,
     "session_id": "<uuid>|null", "ack": <bool>, "payload": {...}}

The MAC is computed over the exact `body` string bytes, so no JSON canonicalisation
is required between Kotlin, Python and TypeScript implementations. Frames before
authentication completes (DEVICE_AUTH handshake) carry no MAC.

See docs/PROTOCOL.md for the full specification.
"""
from __future__ import annotations

import json
import time
import uuid
from collections import deque
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from ..authentication.device_crypto import mac, mac_ok

PROTOCOL_VERSION = "1.0"
SUPPORTED_VERSIONS = ("1.0",)
MAX_FRAME_BYTES = 256 * 1024


class MessageType(str, Enum):
    DEVICE_REGISTER = "DEVICE_REGISTER"
    DEVICE_AUTH = "DEVICE_AUTH"
    DEVICE_HEARTBEAT = "DEVICE_HEARTBEAT"
    DEVICE_STATUS = "DEVICE_STATUS"
    SESSION_REQUEST = "SESSION_REQUEST"
    SESSION_ACCEPT = "SESSION_ACCEPT"
    SESSION_REJECT = "SESSION_REJECT"
    SESSION_END = "SESSION_END"
    SCREEN_STREAM_START = "SCREEN_STREAM_START"
    SCREEN_STREAM_STOP = "SCREEN_STREAM_STOP"
    WEBRTC_SIGNAL = "WEBRTC_SIGNAL"
    REMOTE_INPUT = "REMOTE_INPUT"
    COMMAND_REQUEST = "COMMAND_REQUEST"
    COMMAND_RESPONSE = "COMMAND_RESPONSE"
    FILE_TRANSFER_REQUEST = "FILE_TRANSFER_REQUEST"
    FILE_TRANSFER_STATUS = "FILE_TRANSFER_STATUS"
    ACK = "ACK"
    ERROR = "ERROR"


class ErrorCode(str, Enum):
    BAD_FRAME = "BAD_FRAME"
    UNSUPPORTED_VERSION = "UNSUPPORTED_VERSION"
    BAD_MAC = "BAD_MAC"
    REPLAY = "REPLAY"
    STALE = "STALE"
    AUTH_FAILED = "AUTH_FAILED"
    REVOKED = "REVOKED"
    RATE_LIMITED = "RATE_LIMITED"
    INVALID_PAYLOAD = "INVALID_PAYLOAD"
    NO_SESSION = "NO_SESSION"
    NOT_PERMITTED = "NOT_PERMITTED"
    INTERNAL = "INTERNAL"


class ProtocolError(Exception):
    def __init__(self, code: ErrorCode, message: str, fatal: bool = False):
        super().__init__(message)
        self.code = code
        self.message = message
        self.fatal = fatal


class Body(BaseModel):
    id: str
    type: MessageType
    ts: int
    seq: int = Field(ge=0)
    session_id: str | None = None
    ack: bool = False
    payload: dict[str, Any] = Field(default_factory=dict)

    @field_validator("id")
    @classmethod
    def _id_len(cls, v: str) -> str:
        if not 1 <= len(v) <= 64:
            raise ValueError("id length")
        return v


def now_ms() -> int:
    return int(time.time() * 1000)


def make_body(mtype: MessageType, payload: dict | None = None, *, seq: int, session_id: str | None = None,
              ack: bool = False, msg_id: str | None = None) -> dict:
    return {
        "id": msg_id or str(uuid.uuid4()),
        "type": mtype.value,
        "ts": now_ms(),
        "seq": seq,
        "session_id": session_id,
        "ack": ack,
        "payload": payload or {},
    }


def encode_frame(body: dict, key: bytes | None) -> str:
    body_s = json.dumps(body, separators=(",", ":"))
    frame: dict[str, Any] = {"hlp": PROTOCOL_VERSION, "body": body_s}
    if key is not None:
        frame["mac"] = mac(key, body_s)
    return json.dumps(frame, separators=(",", ":"))


def decode_frame(raw: str, key: bytes | None) -> Body:
    if len(raw) > MAX_FRAME_BYTES:
        raise ProtocolError(ErrorCode.BAD_FRAME, "frame too large", fatal=True)
    try:
        frame = json.loads(raw)
    except json.JSONDecodeError as e:
        raise ProtocolError(ErrorCode.BAD_FRAME, "frame is not JSON") from e
    if not isinstance(frame, dict) or not isinstance(frame.get("body"), str):
        raise ProtocolError(ErrorCode.BAD_FRAME, "frame missing body")
    if frame.get("hlp") not in SUPPORTED_VERSIONS:
        raise ProtocolError(ErrorCode.UNSUPPORTED_VERSION, f"unsupported protocol version {frame.get('hlp')!r}", fatal=True)
    body_s: str = frame["body"]
    if key is not None and not mac_ok(key, body_s, str(frame.get("mac", ""))):
        raise ProtocolError(ErrorCode.BAD_MAC, "message authentication failed", fatal=True)
    try:
        return Body.model_validate_json(body_s)
    except ValidationError as e:
        raise ProtocolError(ErrorCode.BAD_FRAME, f"invalid body: {e.errors()[0]['msg']}") from e


class ReplayGuard:
    """Rejects replayed / reordered / stale frames on one authenticated connection.

    * seq must strictly increase
    * ts must be within +-skew of server time
    * message ids already seen recently are rejected
    """

    def __init__(self, skew_seconds: int = 300, remember: int = 512):
        self.last_seq = -1
        self.skew_ms = skew_seconds * 1000
        self._seen: deque[str] = deque(maxlen=remember)
        self._seen_set: set[str] = set()

    def check(self, body: Body) -> None:
        if abs(now_ms() - body.ts) > self.skew_ms:
            raise ProtocolError(ErrorCode.STALE, "timestamp outside allowed window")
        if body.seq <= self.last_seq:
            raise ProtocolError(ErrorCode.REPLAY, f"sequence {body.seq} <= {self.last_seq}", fatal=True)
        if body.id in self._seen_set:
            raise ProtocolError(ErrorCode.REPLAY, "duplicate message id", fatal=True)
        self.last_seq = body.seq
        if len(self._seen) == self._seen.maxlen:
            self._seen_set.discard(self._seen[0])
        self._seen.append(body.id)
        self._seen_set.add(body.id)


# ---------------------------------------------------------------- payload schemas


class AuthHello(BaseModel):
    stage: Literal["hello"]
    device_id: str = Field(min_length=36, max_length=36)
    client_nonce: str = Field(min_length=16, max_length=128)
    versions: list[str] = Field(default_factory=lambda: [PROTOCOL_VERSION])
    app_version: str = Field(default="", max_length=32)


class AuthResponse(BaseModel):
    stage: Literal["response"]
    proof: str = Field(min_length=64, max_length=64)


class DeviceStatusPayload(BaseModel):
    battery_percent: int | None = Field(default=None, ge=0, le=100)
    charging: bool | None = None
    android_version: str | None = Field(default=None, max_length=32)
    sdk_int: int | None = None
    model: str | None = Field(default=None, max_length=128)
    manufacturer: str | None = Field(default=None, max_length=128)
    network: dict[str, Any] | None = None
    storage: dict[str, Any] | None = None
    capabilities: dict[str, bool] | None = None
    app_version: str | None = Field(default=None, max_length=32)


class SessionAcceptPayload(BaseModel):
    granted: dict[str, bool] = Field(default_factory=dict)


class SessionEndPayload(BaseModel):
    reason: str = Field(default="", max_length=255)


class CommandResponsePayload(BaseModel):
    command_id: str = Field(max_length=64)
    ok: bool
    result: dict[str, Any] = Field(default_factory=dict)
    error: str | None = Field(default=None, max_length=500)


class WebRtcSignalPayload(BaseModel):
    kind: Literal["offer", "answer", "ice", "bye"]
    sdp: str | None = Field(default=None, max_length=64_000)
    candidate: dict[str, Any] | None = None


class FileTransferStatusPayload(BaseModel):
    transfer_id: str = Field(max_length=64)
    state: Literal["transferring", "completed", "failed", "cancelled"]
    progress: int = Field(default=0, ge=0)
    error: str | None = Field(default=None, max_length=255)


class AckPayload(BaseModel):
    ref: str = Field(max_length=64)


# Commands the host may ask a device to run. The device additionally enforces
# the owner's per-capability grants.
ALLOWED_COMMANDS: dict[str, str] = {
    "device.info": "device_info",
    "storage.info": "device_info",
    "network.diagnostics": "device_info",
    "apps.list": "apps",
    "apps.info": "apps",
    "apps.launch": "apps",
    "apps.install": "apps",
}

PACKAGE_RE = r"^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z0-9_]+)+$"


class CommandRequestIn(BaseModel):
    """Command as submitted by a dashboard user (validated before forwarding)."""

    command: str
    args: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _check(self) -> "CommandRequestIn":
        if self.command not in ALLOWED_COMMANDS:
            raise ValueError(f"command {self.command!r} is not allowed")
        if self.command in ("apps.launch", "apps.info"):
            pkg = self.args.get("package")
            import re

            if not isinstance(pkg, str) or len(pkg) > 255 or not re.match(PACKAGE_RE, pkg):
                raise ValueError("args.package must be a valid Android package name")
            self.args = {"package": pkg}
        elif self.command == "apps.install":
            tid = self.args.get("transfer_id")
            if not isinstance(tid, str) or len(tid) > 64:
                raise ValueError("args.transfer_id required")
            self.args = {"transfer_id": tid}
        elif self.command == "network.diagnostics":
            self.args = {}
        else:
            self.args = {}
        return self


def _unit(v: Any) -> float:
    if not isinstance(v, (int, float)) or isinstance(v, bool) or not 0.0 <= float(v) <= 1.0:
        raise ValueError("coordinates must be numbers in [0,1]")
    return float(v)


class RemoteInputIn(BaseModel):
    action: Literal["tap", "long_press", "swipe", "scroll", "key", "text"]
    x: float | None = None
    y: float | None = None
    x2: float | None = None
    y2: float | None = None
    duration_ms: int | None = Field(default=None, ge=1, le=5000)
    direction: Literal["up", "down", "left", "right"] | None = None
    key: Literal["back", "home", "recents", "notifications", "quick_settings", "enter", "backspace",
                 # laptops / PCs (HOSTLINK for laptop)
                 "escape", "tab", "space", "delete", "win", "alt_tab", "task_view", "show_desktop",
                 "copy", "paste", "cut", "select_all", "undo", "redo", "close_window", "task_manager",
                 "arrow_up", "arrow_down", "arrow_left", "arrow_right", "page_up", "page_down"] | None = None
    drag: bool | None = None  # laptops: a swipe drags (hold mouse button) instead of scrolling
    mods: list[Literal["ctrl", "shift"]] | None = Field(default=None, max_length=2)  # laptops: ctrl/shift + click (pick several tabs or files)
    text: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def _check(self) -> "RemoteInputIn":
        a = self.action
        if a in ("tap", "long_press", "swipe", "scroll"):
            self.x, self.y = _unit(self.x), _unit(self.y)
        if a == "swipe":
            self.x2, self.y2 = _unit(self.x2), _unit(self.y2)
        if a == "scroll" and self.direction is None:
            raise ValueError("scroll needs direction")
        if a == "key" and self.key is None:
            raise ValueError("key action needs key")
        if a == "text" and not self.text:
            raise ValueError("text action needs text")
        return self


def to_payload(model: BaseModel) -> dict:
    return model.model_dump(exclude_none=True)
