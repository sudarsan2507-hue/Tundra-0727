"""Connection to the HOSTLINK server: stays connected (reconnects forever), asks the owner
before every session (unless they chose "always allow" for that person), streams the screen
over WebRTC and runs mouse/keyboard input. Runs its own asyncio loop in a background thread;
the window (ui.py) talks to it through `emit` and the thread-safe methods below."""
from __future__ import annotations

import asyncio
import base64
import logging
import threading
from typing import Callable

import httpx

from . import VERSION, system
from .protocol import AuthError, Connection

log = logging.getLogger("hostlink.agent")

try:  # screen text needs more than aiortc's default 1.5 Mbit/s cap to stay sharp
    import aiortc.codecs.vpx as _vpx
    _vpx.DEFAULT_BITRATE, _vpx.MAX_BITRATE = 1_500_000, 5_000_000
except Exception:
    pass

GRANT = {"screen": True, "remote_input": True, "device_info": True, "apps": False, "files": False}


def pair_with_login(server: str, username: str, password: str, name: str) -> dict:
    """Signs in with the HOSTLINK account (admin), makes a one-time pairing code and uses it."""
    server = server.strip().rstrip("/")
    with httpx.Client(timeout=30, follow_redirects=True) as c:
        r = c.post(f"{server}/api/v1/auth/login", json={"username": username, "password": password})
        if r.status_code in (401, 403):
            raise ValueError("wrong username or password")
        r.raise_for_status()
        tok = r.json()["access_token"]
        r = c.post(f"{server}/api/v1/pairing", json={"label": name}, headers={"authorization": f"Bearer {tok}"})
        if r.status_code == 403:
            raise ValueError("this account may not add devices (an admin account is needed)")
        r.raise_for_status()
        return pair_with_code(server, r.json()["token"], name)


def pair_with_code(server: str, token: str, name: str) -> dict:
    """token: the pairing code, or the whole QR text ({"hostlink":1,"server":...,"token":...})."""
    import json
    token = token.strip()
    if token.startswith("{"):
        q = json.loads(token)
        server, token = q.get("server", server), q["token"]
    server = server.strip().rstrip("/")
    r = httpx.post(f"{server}/api/v1/devices/register", timeout=30, json={
        "type": "DEVICE_REGISTER", "pairing_token": token, "name": name, "model": "Laptop / PC",
        "manufacturer": "", "android_version": system.os_label(), "sdk_int": 0, "app_version": f"desktop-{VERSION}"[:32]})
    if r.status_code == 401:
        raise ValueError("pairing code invalid, used or expired")
    r.raise_for_status()
    j = r.json()
    return {"server": server, "device_id": j["device_id"], "ws_url": j["ws_url"],
            "secret": system.protect(base64.b64decode(j["device_secret"]))}


class Agent:
    def __init__(self, store: system.Store, emit: Callable[..., None]):
        self.store, self.emit = store, emit
        self.loop = asyncio.new_event_loop()
        self.conn: Connection | None = None
        self.session: str | None = None
        self.session_by: str = ""
        self.pending: dict[str, asyncio.Future] = {}
        self.pc = None
        self.track = None
        self.control = None
        self._stop = False
        self._task = None

    # ---------------------------------------------------------------- thread plumbing
    def start(self) -> None:
        threading.Thread(target=self._run_loop, name="hostlink-net", daemon=True).start()

    def _run_loop(self) -> None:
        asyncio.set_event_loop(self.loop)
        self._task = self.loop.create_task(self.run())
        self.loop.run_forever()

    def call(self, coro) -> None:
        asyncio.run_coroutine_threadsafe(coro, self.loop)

    def answer(self, session_id: str, allow: bool, always: bool) -> None:
        """From the window: the owner's answer to a request."""
        def _set():
            f = self.pending.get(session_id)
            if f and not f.done():
                f.set_result((allow, always))
        self.loop.call_soon_threadsafe(_set)

    def stop_session(self) -> None:
        self.call(self.end_session("ended by the laptop owner", notify=True))

    def shutdown(self) -> None:
        self._stop = True
        self.call(self._shutdown())

    async def _shutdown(self) -> None:
        await self.end_session("HOSTLINK closed on the laptop", notify=True)
        if self.conn:
            await self.conn.close()

    # ---------------------------------------------------------------- connection loop
    async def run(self) -> None:
        backoff = 2
        while not self._stop:
            if not self.store.paired:
                self.emit("status", text="Not connected yet", ok=False)
                await asyncio.sleep(1)
                continue
            self.conn = Connection(self.store.get("ws_url"), self.store.get("device_id"), self.store.secret(), f"desktop-{VERSION}")
            try:
                self.emit("status", text="Connecting…", ok=False)
                info = await self.conn.connect()
                backoff = 2
                self.emit("status", text=f"Connected to {self.store.get('server', '').split('://')[-1]}", ok=True)
                await self.send_status()
                hb = asyncio.create_task(self._heartbeat(info.get("heartbeat_interval", 25)))
                handlers: set[asyncio.Task] = set()  # hold references so running handlers are not garbage-collected
                try:
                    while True:
                        m = await self.conn.recv(timeout=info.get("heartbeat_interval", 25) * 3)
                        task = asyncio.create_task(self._handle(m))
                        handlers.add(task)
                        task.add_done_callback(handlers.discard)
                finally:
                    hb.cancel()
            except AuthError as e:
                code = str(e)
                text = "This laptop was removed on the website. Pair it again." if code in ("REVOKED", "AUTH_FAILED") else f"Refused: {code}"
                self.emit("status", text=text, ok=False, revoked=True)
                await asyncio.sleep(30)
            except Exception as e:
                log.info("connection lost: %s", e)
                self.emit("status", text=f"Offline, retrying in {backoff}s…", ok=False)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60)
            finally:
                await self.end_session("connection lost", notify=False)

    async def _heartbeat(self, every: int) -> None:
        while True:
            await asyncio.sleep(every)
            pct, plugged = system.battery()
            await self.conn.send("DEVICE_HEARTBEAT", {"battery_percent": pct, "charging": plugged} if pct is not None else {})

    async def send_status(self) -> None:
        pct, plugged = system.battery()
        await self.conn.send("DEVICE_STATUS", {
            "battery_percent": pct, "charging": plugged, "model": "Laptop / PC", "manufacturer": system.computer_name()[:128],
            "android_version": system.os_label(), "sdk_int": 0, "app_version": f"desktop-{VERSION}"[:32],
            "capabilities": {"screen": True, "remote_input": True, "device_info": True, "apps": False, "files": False}})

    # ---------------------------------------------------------------- messages
    async def _handle(self, m: dict) -> None:
        t, sid, p = m.get("type"), m.get("session_id"), m.get("payload") or {}
        try:
            if m.get("ack") and t != "ACK":
                await self.conn.send("ACK", {"ref": m["id"]})
            if t == "SESSION_REQUEST":
                await self._on_request(sid, p)
            elif t == "SESSION_END":
                if sid in self.pending and not self.pending[sid].done():
                    self.pending[sid].set_result((False, False))
                if sid == self.session:
                    await self.end_session(p.get("reason") or "ended", notify=False)
            elif sid != self.session or not sid:
                if t in ("SCREEN_STREAM_START", "REMOTE_INPUT", "COMMAND_REQUEST", "WEBRTC_SIGNAL"):
                    await self.conn.send("ERROR", {"code": "NO_SESSION", "message": "no active session on this laptop"}, sid)
            elif t == "SCREEN_STREAM_START":
                await self._start_stream(sid, p)
            elif t == "SCREEN_STREAM_STOP":
                await self._stop_stream()
            elif t == "WEBRTC_SIGNAL":
                await self._on_signal(p)
            elif t == "REMOTE_INPUT":
                err = await asyncio.get_running_loop().run_in_executor(None, self._control().apply, p)
                if err:
                    await self.conn.send("ERROR", {"code": "INVALID_PAYLOAD", "message": err}, sid)
            elif t == "COMMAND_REQUEST":
                cmd = p.get("command")
                if cmd in ("device.info", "storage.info", "network.diagnostics"):
                    res = {"ok": True, "result": system.info()}
                else:
                    res = {"ok": False, "error": f"{cmd} is not available on laptops yet"}
                await self.conn.send("COMMAND_RESPONSE", {"command_id": p.get("command_id", ""), **res}, sid)
        except Exception:
            log.exception("handling %s failed", t)

    def _control(self):
        if self.control is None:
            from .control import Control
            self.control = Control()
        return self.control

    async def _on_request(self, sid: str, p: dict) -> None:
        who = str(p.get("requested_by") or "someone")
        if self.session or self.pending:
            await self.conn.send("SESSION_REJECT", {"reason": "another session is in progress"}, sid)
            return
        if who in self.store.get("trusted", []):
            allow, always = True, False
            self.emit("notice", text=f"{who} connected (always allowed)")
        else:
            fut = asyncio.get_running_loop().create_future()
            self.pending[sid] = fut
            self.emit("request", session_id=sid, who=who, timeout=int(p.get("timeout_seconds") or 60))
            try:
                allow, always = await asyncio.wait_for(fut, int(p.get("timeout_seconds") or 60))
            except asyncio.TimeoutError:
                allow, always = False, False
            finally:
                self.pending.pop(sid, None)
                self.emit("request_closed", session_id=sid)
        if not allow:
            await self.conn.send("SESSION_REJECT", {"reason": "declined on the laptop"}, sid)
            return
        if always:
            self.store.set("trusted", sorted(set(self.store.get("trusted", [])) | {who}))
        self.session, self.session_by = sid, who
        await self.conn.send("SESSION_ACCEPT", {"granted": GRANT}, sid)
        self.emit("session", who=who)

    async def end_session(self, reason: str, notify: bool) -> None:
        sid = self.session
        await self._stop_stream()
        if sid is None:
            return
        self.session = None
        if notify and self.conn:
            try:
                await self.conn.send("SESSION_END", {"reason": reason}, sid)
            except Exception:
                pass
        self.emit("session_end", reason=reason)

    # ---------------------------------------------------------------- WebRTC
    async def _start_stream(self, sid: str, p: dict) -> None:
        from aiortc import RTCConfiguration, RTCIceServer, RTCPeerConnection
        from .screen import ScreenTrack
        await self._stop_stream()
        servers = [RTCIceServer(urls=s["urls"], username=s.get("username"), credential=s.get("credential"))
                   for s in p.get("ice_servers", []) if s.get("urls")]
        self.pc = pc = RTCPeerConnection(RTCConfiguration(iceServers=servers))
        self.track = ScreenTrack(int(p.get("max_width") or 1080), int(p.get("max_fps") or 30), self._control().pointer)
        pc.addTrack(self.track)

        @pc.on("connectionstatechange")
        async def _state():
            if pc.connectionState in ("failed", "closed") and self.pc is pc:
                self.emit("notice", text="screen view ended")

        await pc.setLocalDescription(await pc.createOffer())  # aiortc gathers all candidates here
        w, h = self.track.size
        await self.conn.send("SCREEN_STREAM_START", {"width": w, "height": h, "width_limit": p.get("max_width")}, sid)
        await self.conn.send("WEBRTC_SIGNAL", {"kind": "offer", "sdp": pc.localDescription.sdp}, sid)
        self.emit("streaming", on=True)

    async def _on_signal(self, p: dict) -> None:
        from aiortc import RTCSessionDescription
        from aiortc.sdp import candidate_from_sdp
        if not self.pc:
            return
        if p.get("kind") == "answer" and p.get("sdp"):
            await self.pc.setRemoteDescription(RTCSessionDescription(sdp=p["sdp"], type="answer"))
        elif p.get("kind") == "ice" and (p.get("candidate") or {}).get("candidate"):
            c = p["candidate"]
            cand = candidate_from_sdp(c["candidate"].split(":", 1)[1])
            cand.sdpMid, cand.sdpMLineIndex = c.get("sdpMid"), c.get("sdpMLineIndex")
            await self.pc.addIceCandidate(cand)

    async def _stop_stream(self) -> None:
        pc, self.pc = self.pc, None
        if self.track:
            self.track.stop()
            self.track = None
        if pc:
            await pc.close()
            self.emit("streaming", on=False)
