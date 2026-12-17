"""The laptop program's protocol code must produce exactly what the server expects."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "desktop-agent"))
os.environ.setdefault("HOSTLINK_DATA_KEY", "test")

from app.authentication import device_crypto as server  # noqa: E402
from app.protocol import hlp  # noqa: E402
from hostlink_desktop import protocol as agent  # noqa: E402
from hostlink_desktop import screen, system  # noqa: E402


def test_crypto_matches_server():
    s, cn, sn = os.urandom(32), "c" * 32, "s" * 32
    assert agent.auth_proof(s, "1.0", "dev", cn, sn) == server.auth_proof(s, "1.0", "dev", cn, sn)
    assert agent.server_proof(s, "1.0", "dev", cn, sn) == server.server_proof(s, "1.0", "dev", cn, sn)
    assert agent.derive_message_key(s, cn, sn) == server.derive_message_key(s, cn, sn)


def test_frames_roundtrip_with_server():
    key = os.urandom(32)
    raw = agent.encode_frame(agent.make_body("DEVICE_STATUS", {"battery_percent": 50}, 3, "sid"), key)
    b = hlp.decode_frame(raw, key)
    assert b.type.value == "DEVICE_STATUS" and b.payload["battery_percent"] == 50 and b.session_id == "sid"
    back = hlp.encode_frame(hlp.make_body(hlp.MessageType.REMOTE_INPUT, {"action": "tap"}, seq=1), key)
    assert agent.decode_frame(back, key)["payload"] == {"action": "tap"}


def test_bad_mac_rejected():
    raw = agent.encode_frame(agent.make_body("ACK", {}, 1), b"k" * 32)
    try:
        agent.decode_frame(raw, b"x" * 32)
    except ValueError:
        return
    raise AssertionError("bad MAC accepted")


def test_fit_keeps_shape():
    assert screen.fit(1920, 1080, 720) == (1280, 720)
    assert screen.fit(1920, 1080, 1080) == (1920, 1080)
    assert screen.fit(1366, 768, 1080) == (1366, 768)


def test_store_secret_roundtrip(tmp_path):
    st = system.Store(tmp_path)
    st.data.update({"device_id": "d", "ws_url": "ws://x", "secret": system.protect(b"abc")})
    st.save()
    st2 = system.Store(tmp_path)
    assert st2.paired and st2.secret() == b"abc" and st2.get("stay_awake") is False


def test_update_version_and_swap(tmp_path):
    from hostlink_desktop import updater
    assert updater.build_number("1.0.57") == 57 and updater.build_number("dev") == 0
    exe, new = tmp_path / "HOSTLINK-laptop.exe", tmp_path / "HOSTLINK-laptop.new.exe"
    exe.write_bytes(b"old"); new.write_bytes(b"new")
    old = updater.swap(new, exe)
    assert exe.read_bytes() == b"new" and old.read_bytes() == b"old" and not new.exists()


def test_update_download_rejects_bad_checksum(tmp_path, monkeypatch):
    import hashlib
    import httpx
    from hostlink_desktop import updater
    body = b"x" * 1000
    transport = httpx.MockTransport(lambda req: httpx.Response(200, content=body))
    monkeypatch.setattr(httpx, "stream", lambda method, url, **kw: httpx.Client(transport=transport).stream(method, url))
    good = {"url": "https://example.invalid/a.exe", "sha256": hashlib.sha256(body).hexdigest()}
    assert updater.download(good, tmp_path / "a.exe").read_bytes() == body
    try:
        updater.download({**good, "sha256": "0" * 64}, tmp_path / "b.exe")
    except ValueError:
        assert not (tmp_path / "b.exe").exists()
        return
    raise AssertionError("damaged download accepted")


def test_background_options_turned_off_once(tmp_path):
    from hostlink_desktop import system
    (tmp_path / "settings.json").write_text('{"stay_awake": true, "autostart": true, "lid_keep_running": true}')
    st = system.Store(tmp_path)
    assert not st.get("stay_awake") and not st.get("autostart") and not st.get("lid_keep_running")
    st.set("stay_awake", True)  # the owner ticks it again: it stays on
    assert system.Store(tmp_path).get("stay_awake") is True


def test_ctrl_click_holds_modifier():
    import pytest
    try:
        from hostlink_desktop import control  # pynput needs a screen
    except ImportError as e:
        pytest.skip(f"no display: {e}")
    c = control.Control.__new__(control.Control)
    log = []
    class KB:
        def press(self, k): log.append(("press", k))
        def release(self, k): log.append(("release", k))
    c.kb = KB()
    c.apply = control.Control.apply.__get__(c)
    seen = []
    orig = control.Control.apply
    def inner(p):
        if p.get("mods"):
            return orig(c, p)
        seen.append(p)
    c.apply = inner
    orig(c, {"action": "tap", "x": 0.5, "y": 0.5, "mods": ["ctrl"]})
    assert seen == [{"action": "tap", "x": 0.5, "y": 0.5}]
    assert log == [("press", control.MODS["ctrl"]), ("release", control.MODS["ctrl"])]
