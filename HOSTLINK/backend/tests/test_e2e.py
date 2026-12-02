"""End-to-end tests against a live uvicorn server using the reference HLP device client."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json

import httpx
import pytest
import websockets

from app.protocol.hlp import MessageType, encode_frame, make_body
from tools.hlp_device import AuthError, HlpDevice

from .conftest import auth


def dev_for(server: str, creds: dict) -> HlpDevice:
    return HlpDevice(creds["ws_url"], creds["device_id"], base64.b64decode(creds["device_secret"]))


async def dashboard_ws(server: str, token: str):
    ws = await websockets.connect(server.replace("http", "ws") + "/ws/dashboard")
    await ws.send(json.dumps({"type": "auth", "token": token}))
    hello = json.loads(await ws.recv())
    assert hello["type"] == "hello"
    return ws


async def wait_event(ws, etype: str, timeout: float = 5.0, pred=lambda e: True) -> dict:
    end = asyncio.get_running_loop().time() + timeout
    while True:
        e = json.loads(await asyncio.wait_for(ws.recv(), end - asyncio.get_running_loop().time()))
        if e["type"] == etype and pred(e):
            return e


async def start_active_session(server, token, dev, granted=None):
    async with httpx.AsyncClient() as c:
        r = await c.post(server + "/api/v1/sessions", json={"device_id": dev.device_id}, headers=auth(token))
        assert r.status_code == 201, r.text
        sid = r.json()["id"]
    req = await dev.recv_type(MessageType.SESSION_REQUEST)
    assert req["session_id"] == sid
    await dev.send(MessageType.SESSION_ACCEPT, {"granted": granted or {
        "screen": True, "remote_input": True, "device_info": True, "apps": True, "files": True}}, session_id=sid)
    for _ in range(50):
        async with httpx.AsyncClient() as c:
            if (await c.get(server + f"/api/v1/sessions/{sid}", headers=auth(token))).json()["state"] == "active":
                return sid
        await asyncio.sleep(0.05)
    raise AssertionError("session never became active")


async def test_health(server):
    async with httpx.AsyncClient() as c:
        assert (await c.get(server + "/healthz")).json()["status"] == "ok"
        assert (await c.get(server + "/readyz")).status_code == 200


async def test_login_rejects_bad_password(server):
    async with httpx.AsyncClient() as c:
        r = await c.post(server + "/api/v1/auth/login", json={"username": "admin", "password": "nope"})
        assert r.status_code == 401
        assert (await c.get(server + "/api/v1/devices")).status_code == 401


async def test_pairing_token_single_use(server, admin_token):
    async with httpx.AsyncClient() as c:
        r = await c.post(server + "/api/v1/pairing", json={}, headers=auth(admin_token))
        qr = json.loads(r.json()["qr_payload"])
        assert qr["server"] == server and qr["token"] == r.json()["token"]
        body = {"pairing_token": qr["token"], "name": "A"}
        assert (await c.post(server + "/api/v1/devices/register", json=body)).status_code == 201
        assert (await c.post(server + "/api/v1/devices/register", json=body)).status_code == 401


async def test_device_auth_and_online_status(server, admin_token, paired_device):
    dev = dev_for(server, paired_device)
    info = await dev.connect()
    assert info["stage"] == "ok" and info["heartbeat_interval"] > 0
    await dev.send(MessageType.DEVICE_STATUS, {"battery_percent": 42, "charging": True, "model": "Pixel 3"})
    await dev.send(MessageType.DEVICE_HEARTBEAT, {})
    pong = await dev.recv_type(MessageType.DEVICE_HEARTBEAT)
    assert "pong" in pong["payload"]
    async with httpx.AsyncClient() as c:
        d = (await c.get(server + f"/api/v1/devices/{dev.device_id}", headers=auth(admin_token))).json()
        assert d["online"] is True and d["battery_percent"] == 42 and d["charging"] is True
        st = (await c.get(server + "/api/v1/stats", headers=auth(admin_token))).json()
        assert st["online"] >= 1
    await dev.close()
    await asyncio.sleep(0.2)
    async with httpx.AsyncClient() as c:
        d = (await c.get(server + f"/api/v1/devices/{dev.device_id}", headers=auth(admin_token))).json()
        assert d["online"] is False


async def test_reconnect_without_reregistration(server, paired_device):
    for _ in range(3):
        dev = dev_for(server, paired_device)
        assert (await dev.connect())["stage"] == "ok"
        await dev.close()


async def test_wrong_secret_rejected(server, paired_device):
    bad = dict(paired_device, device_secret=base64.b64encode(b"\x00" * 32).decode())
    with pytest.raises(AuthError):
        await dev_for(server, bad).connect()


async def test_replay_and_bad_mac_close_connection(server, paired_device):
    dev = dev_for(server, paired_device)
    await dev.connect()
    body = await dev.send(MessageType.DEVICE_HEARTBEAT, {})
    await dev.recv_type(MessageType.DEVICE_HEARTBEAT)
    await dev.send(MessageType.DEVICE_HEARTBEAT, raw_body=body)  # replay identical frame
    err = await dev.recv_type(MessageType.ERROR)
    assert err["payload"]["code"] == "REPLAY"
    with pytest.raises(websockets.ConnectionClosed):
        await dev.recv(2)

    dev2 = dev_for(server, paired_device)
    await dev2.connect()
    frame = json.loads(encode_frame(make_body(MessageType.DEVICE_HEARTBEAT, {}, seq=99), dev2.key))
    frame["mac"] = "0" * 64
    await dev2.ws.send(json.dumps(frame))
    err = await dev2.recv_type(MessageType.ERROR)
    assert err["payload"]["code"] == "BAD_MAC"


async def test_full_session_flow(server, admin_token, paired_device):
    dev = dev_for(server, paired_device)
    await dev.connect()
    dash = await dashboard_ws(server, admin_token)
    sid = await start_active_session(server, admin_token, dev)

    # command round trip
    async def device_answers():
        req = await dev.recv_type(MessageType.COMMAND_REQUEST)
        assert req["payload"]["command"] == "apps.list"
        await dev.send(MessageType.COMMAND_RESPONSE, {"command_id": req["payload"]["command_id"], "ok": True,
                                                      "result": {"apps": [{"package": "com.example"}]}}, session_id=sid)
    task = asyncio.create_task(device_answers())
    async with httpx.AsyncClient() as c:
        r = await c.post(server + f"/api/v1/sessions/{sid}/commands", json={"command": "apps.list"}, headers=auth(admin_token))
    await task
    assert r.status_code == 200 and r.json()["status"] == "ok"
    assert r.json()["result"]["apps"][0]["package"] == "com.example"

    # disallowed command rejected before reaching device
    async with httpx.AsyncClient() as c:
        r = await c.post(server + f"/api/v1/sessions/{sid}/commands", json={"command": "shell", "args": {}}, headers=auth(admin_token))
    assert r.status_code == 422

    # WebRTC signalling + remote input relayed dashboard -> device
    await dash.send(json.dumps({"type": "session.join", "session_id": sid}))
    await wait_event(dash, "session.updated", pred=lambda e: e["session"]["id"] == sid)
    await dash.send(json.dumps({"type": "stream.start", "session_id": sid, "data": {"max_width": 720}}))
    start = await dev.recv_type(MessageType.SCREEN_STREAM_START)
    assert start["payload"]["max_width"] == 720
    assert any("turn:" in u for s in start["payload"]["ice_servers"] for u in s["urls"])
    await dev.send(MessageType.WEBRTC_SIGNAL, {"kind": "offer", "sdp": "v=0 fake"}, session_id=sid)
    sig = await wait_event(dash, "signal")
    assert sig["data"]["kind"] == "offer"
    await dash.send(json.dumps({"type": "signal", "session_id": sid, "data": {"kind": "answer", "sdp": "v=0 ans"}}))
    ans = await dev.recv_type(MessageType.WEBRTC_SIGNAL)
    assert ans["payload"]["kind"] == "answer"
    await dash.send(json.dumps({"type": "input", "session_id": sid, "data": {"action": "tap", "x": 0.5, "y": 0.5}}))
    inp = await dev.recv_type(MessageType.REMOTE_INPUT)
    assert inp["payload"] == {"action": "tap", "x": 0.5, "y": 0.5}
    await dash.send(json.dumps({"type": "input", "session_id": sid, "data": {"action": "tap", "x": 5, "y": 0.5}}))
    assert (await wait_event(dash, "error"))["type"] == "error"

    # device owner ends the session -> host is notified, further input refused
    await dev.send(MessageType.SESSION_END, {"reason": "owner pressed stop"}, session_id=sid)
    ev = await wait_event(dash, "session.updated", pred=lambda e: e["session"]["state"] == "ended")
    assert ev["session"]["ended_by"] == "device"
    await dash.send(json.dumps({"type": "input", "session_id": sid, "data": {"action": "key", "key": "back"}}))
    assert "ended" in (await wait_event(dash, "error"))["message"]
    await dash.close()
    await dev.close()


async def test_capability_not_granted(server, admin_token, paired_device):
    dev = dev_for(server, paired_device)
    await dev.connect()
    sid = await start_active_session(server, admin_token, dev, granted={"device_info": True})
    async with httpx.AsyncClient() as c:
        r = await c.post(server + f"/api/v1/sessions/{sid}/commands", json={"command": "apps.list"}, headers=auth(admin_token))
        assert r.status_code == 403
        r = await c.post(server + f"/api/v1/sessions/{sid}/end", headers=auth(admin_token))
        assert r.json()["state"] == "ended"
    end = await dev.recv_type(MessageType.SESSION_END)
    assert end["session_id"] == sid
    await dev.close()


async def test_session_rejected_by_owner(server, admin_token, paired_device):
    dev = dev_for(server, paired_device)
    await dev.connect()
    async with httpx.AsyncClient() as c:
        sid = (await c.post(server + "/api/v1/sessions", json={"device_id": dev.device_id}, headers=auth(admin_token))).json()["id"]
        await dev.recv_type(MessageType.SESSION_REQUEST)
        await dev.send(MessageType.SESSION_REJECT, {"reason": "no thanks"}, session_id=sid)
        await asyncio.sleep(0.2)
        assert (await c.get(server + f"/api/v1/sessions/{sid}", headers=auth(admin_token))).json()["state"] == "rejected"
    await dev.close()


async def test_file_transfers_both_directions(server, admin_token, paired_device):
    dev = dev_for(server, paired_device)
    await dev.connect()
    sid = await start_active_session(server, admin_token, dev)
    data = b"hello hostlink " * 1000
    async with httpx.AsyncClient() as c:
        # host -> device
        r = await c.post(server + f"/api/v1/sessions/{sid}/files/to-device", files={"file": ("../../etc/notes.txt", data)},
                         headers=auth(admin_token))
        assert r.status_code == 201, r.text
        assert r.json()["filename"] == "notes.txt"
        offer = (await dev.recv_type(MessageType.FILE_TRANSFER_REQUEST))["payload"]
        assert offer["sha256"] == hashlib.sha256(data).hexdigest()
        bad = await c.get(server + offer["url"], headers={"X-Transfer-Token": "wrong"})
        assert bad.status_code == 403
        got = await c.get(server + offer["url"], headers={"X-Transfer-Token": offer["token"]})
        assert got.content == data
        await dev.send(MessageType.FILE_TRANSFER_STATUS, {"transfer_id": offer["transfer_id"], "state": "completed",
                                                          "progress": len(data)}, session_id=sid)
        # device -> host
        r = await c.post(server + f"/api/v1/sessions/{sid}/files/from-device", data={"note": "logs"}, headers=auth(admin_token))
        req = (await dev.recv_type(MessageType.FILE_TRANSFER_REQUEST))["payload"]
        assert req["direction"] == "from_device"
        up = b"\x00\x01binary" * 500
        r = await c.put(server + req["url"], content=up, headers={
            "X-Transfer-Token": req["token"], "X-Content-SHA256": hashlib.sha256(up).hexdigest(), "X-Filename": "photo.jpg"})
        assert r.status_code == 200 and r.json()["state"] == "completed", r.text
        dl = await c.get(server + f"/api/v1/files/{req['transfer_id']}/download", headers=auth(admin_token))
        assert dl.content == up
        # integrity failure
        r = await c.post(server + f"/api/v1/sessions/{sid}/files/from-device", headers=auth(admin_token))
        req = (await dev.recv_type(MessageType.FILE_TRANSFER_REQUEST))["payload"]
        r = await c.put(server + req["url"], content=b"abc", headers={"X-Transfer-Token": req["token"], "X-Content-SHA256": "0" * 64})
        assert r.status_code == 422
        # cancellation
        r = await c.post(server + f"/api/v1/sessions/{sid}/files/from-device", headers=auth(admin_token))
        req = (await dev.recv_type(MessageType.FILE_TRANSFER_REQUEST))["payload"]
        r = await c.post(server + f"/api/v1/files/{req['transfer_id']}/cancel", headers=auth(admin_token))
        assert r.json()["state"] == "cancelled"
        st = await dev.recv_type(MessageType.FILE_TRANSFER_STATUS)
        assert st["payload"]["state"] == "cancelled"
        r = await c.put(server + req["url"], content=b"abc", headers={"X-Transfer-Token": req["token"]})
        assert r.status_code == 409
        await c.post(server + f"/api/v1/sessions/{sid}/end", headers=auth(admin_token))
    await dev.close()


async def test_rbac_viewer_cannot_control(server, admin_token, paired_device):
    async with httpx.AsyncClient() as c:
        await c.post(server + "/api/v1/users", json={"username": "viewer1", "password": "viewer-pass-123", "role": "viewer"},
                     headers=auth(admin_token))
        vt = (await c.post(server + "/api/v1/auth/login", json={"username": "viewer1", "password": "viewer-pass-123"})).json()["access_token"]
        assert (await c.get(server + "/api/v1/devices", headers=auth(vt))).status_code == 200
        r = await c.post(server + "/api/v1/sessions", json={"device_id": paired_device["device_id"]}, headers=auth(vt))
        assert r.status_code == 403
        r = await c.post(server + f"/api/v1/devices/{paired_device['device_id']}/revoke", headers=auth(vt))
        assert r.status_code == 403
        r = await c.post(server + "/api/v1/pairing", json={}, headers=auth(vt))
        assert r.status_code == 403


async def test_revocation_disconnects_and_blocks(server, admin_token, paired_device):
    dev = dev_for(server, paired_device)
    await dev.connect()
    async with httpx.AsyncClient() as c:
        r = await c.post(server + f"/api/v1/devices/{dev.device_id}/revoke", headers=auth(admin_token))
        assert r.json()["status"] == "revoked"
    with pytest.raises((websockets.ConnectionClosed, asyncio.TimeoutError)):
        while True:
            await dev.recv(2)
    with pytest.raises(AuthError) as e:
        await dev_for(server, paired_device).connect()
    assert e.value.args[0] in ("REVOKED", "AUTH_FAILED")
    async with httpx.AsyncClient() as c:
        audit = (await c.get(server + f"/api/v1/audit?device_id={dev.device_id}", headers=auth(admin_token))).json()
        assert any(a["action"] == "device.revoked" for a in audit)


async def test_dashboard_ws_requires_auth(server):
    ws = await websockets.connect(server.replace("http", "ws") + "/ws/dashboard")
    await ws.send(json.dumps({"type": "auth", "token": "garbage"}))
    msg = json.loads(await ws.recv())
    assert msg["type"] == "error"
    with pytest.raises(websockets.ConnectionClosed):
        await ws.recv()
