"""Simulated device that streams a *synthetic* test pattern over WebRTC (aiortc).

Used to test the dashboard's real WebRTC + signalling path without a phone:

    python -m tools.webrtc_sim_device --state sim.json --input-log inputs.jsonl

It auto-accepts sessions (screen + remote_input + device_info) — test use only — and
appends every REMOTE_INPUT it receives to --input-log. Requires `pip install aiortc`.
"""
from __future__ import annotations

import argparse
import os
import asyncio
import base64
import fractions
import json
import logging
import time
from pathlib import Path

import numpy as np
from aiortc import RTCConfiguration, RTCIceServer, RTCPeerConnection, RTCSessionDescription, VideoStreamTrack
from aiortc.sdp import candidate_from_sdp
from av import VideoFrame

from tools.hlp_device import HlpDevice, MessageType

log = logging.getLogger("webrtc-sim")


class PatternTrack(VideoStreamTrack):
    """360x640 'phone screen' with a moving bar, so the test can verify frames really arrive."""

    def __init__(self) -> None:
        super().__init__()
        self.n = 0

    async def recv(self) -> VideoFrame:
        pts, time_base = await self.next_timestamp()
        # HOSTLINK_SIM_LANDSCAPE=1 simulates a phone turned sideways (640x360).
        w, h = (640, 360) if os.environ.get("HOSTLINK_SIM_LANDSCAPE") else (360, 640)
        img = np.zeros((h, w, 3), np.uint8)
        img[:, :] = (30, 60, 90)
        y = (self.n * 8) % h
        img[y:y + 40, :] = (63, 182, 255)
        img[20:60, 20:w - 20] = (240, 240, 240)
        self.n += 1
        frame = VideoFrame.from_ndarray(img, format="rgb24")
        frame.pts, frame.time_base = pts, time_base
        return frame



def _append_line(path, line: str) -> None:
    with path.open("a") as f:
        f.write(line + "\n")

async def run(state: dict, input_log: Path) -> None:
    dev = HlpDevice(state["ws_url"], state["device_id"], base64.b64decode(state["device_secret"]))
    info = await dev.connect()
    log.info("authenticated")
    await dev.send(MessageType.DEVICE_STATUS, {"battery_percent": 64, "charging": True, "model": "WebRTC Sim", "manufacturer": "HOSTLINK",
                                               "android_version": "sim", "capabilities": {"screen": True, "remote_input": True, "device_info": True, "apps": False, "files": False}})
    pc: RTCPeerConnection | None = None

    async def heartbeat():
        while True:
            await asyncio.sleep(info["heartbeat_interval"])
            await dev.send(MessageType.DEVICE_HEARTBEAT, {})

    heartbeat_task = asyncio.create_task(heartbeat())  # keep a reference so it is not garbage-collected
    while True:
        m = await dev.recv(timeout=3600)
        t, sid, p = m["type"], m.get("session_id"), m.get("payload") or {}
        if t == "SESSION_REQUEST":
            await dev.send(MessageType.SESSION_ACCEPT, {"granted": {"screen": True, "remote_input": True, "device_info": True}}, session_id=sid)
        elif t == "SCREEN_STREAM_START":
            if pc:
                await pc.close()
            servers = [RTCIceServer(urls=s["urls"], username=s.get("username"), credential=s.get("credential"))
                       for s in p.get("ice_servers", []) if not any(u.startswith("stun:stun.l.google") for u in s["urls"])]
            pc = RTCPeerConnection(RTCConfiguration(iceServers=servers))
            pc.addTrack(PatternTrack())
            await pc.setLocalDescription(await pc.createOffer())  # aiortc gathers candidates here (non-trickle)
            await dev.send(MessageType.SCREEN_STREAM_START, {"width_limit": p.get("max_width")}, session_id=sid)
            await dev.send(MessageType.WEBRTC_SIGNAL, {"kind": "offer", "sdp": pc.localDescription.sdp}, session_id=sid)
        elif t == "WEBRTC_SIGNAL" and pc:
            if p["kind"] == "answer":
                await pc.setRemoteDescription(RTCSessionDescription(sdp=p["sdp"], type="answer"))
            elif p["kind"] == "ice" and p.get("candidate", {}).get("candidate"):
                c = p["candidate"]
                cand = candidate_from_sdp(c["candidate"].split(":", 1)[1])
                cand.sdpMid, cand.sdpMLineIndex = c.get("sdpMid"), c.get("sdpMLineIndex")
                await pc.addIceCandidate(cand)
        elif t == "SCREEN_STREAM_STOP" and pc:
            await pc.close()
            pc = None
        elif t == "REMOTE_INPUT":
            await asyncio.to_thread(_append_line, input_log, json.dumps({"ts": time.time(), **p}))
            log.info("input %s", p)
        elif t == "COMMAND_REQUEST":
            await dev.send(MessageType.COMMAND_RESPONSE, {"command_id": p["command_id"], "ok": True,
                                                          "result": {"device": {"model": "WebRTC Sim"}}}, session_id=sid)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", required=True)
    ap.add_argument("--input-log", default="inputs.jsonl")
    a = ap.parse_args()
    asyncio.run(run(json.loads(Path(a.state).read_text()), Path(a.input_log)))


if __name__ == "__main__":
    main()
