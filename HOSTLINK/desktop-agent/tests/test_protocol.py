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
    assert st2.paired and st2.secret() == b"abc" and st2.get("stay_awake") is True
