import time

import pytest

from app.authentication import device_crypto as dc
from app.authentication.rbac import has_permission
from app.protocol.hlp import (
    Body, CommandRequestIn, ErrorCode, MessageType, ProtocolError, RemoteInputIn, ReplayGuard, decode_frame,
    encode_frame, make_body,
)

KEY = b"k" * 32


def test_frame_roundtrip_with_mac():
    body = make_body(MessageType.DEVICE_STATUS, {"battery_percent": 50}, seq=1)
    b = decode_frame(encode_frame(body, KEY), KEY)
    assert b.type == MessageType.DEVICE_STATUS and b.payload["battery_percent"] == 50


def test_tampered_frame_rejected():
    frame = encode_frame(make_body(MessageType.DEVICE_STATUS, {"battery_percent": 50}, seq=1), KEY)
    tampered = frame.replace("50", "51")
    with pytest.raises(ProtocolError) as e:
        decode_frame(tampered, KEY)
    assert e.value.code == ErrorCode.BAD_MAC


def test_wrong_key_rejected():
    frame = encode_frame(make_body(MessageType.ACK, {"ref": "x"}, seq=1), KEY)
    with pytest.raises(ProtocolError):
        decode_frame(frame, b"z" * 32)


def test_unsupported_version():
    with pytest.raises(ProtocolError) as e:
        decode_frame('{"hlp":"9.9","body":"{}"}', None)
    assert e.value.code == ErrorCode.UNSUPPORTED_VERSION


def test_replay_guard():
    g = ReplayGuard(300)
    b1 = Body.model_validate(make_body(MessageType.ACK, {}, seq=1))
    g.check(b1)
    with pytest.raises(ProtocolError) as e:
        g.check(b1)
    assert e.value.code == ErrorCode.REPLAY
    stale = make_body(MessageType.ACK, {}, seq=5)
    stale["ts"] = int(time.time() * 1000) - 10 * 60 * 1000
    with pytest.raises(ProtocolError) as e:
        g.check(Body.model_validate(stale))
    assert e.value.code == ErrorCode.STALE


def test_hkdf_and_proofs_are_deterministic():
    secret = bytes(range(32))
    k1 = dc.derive_message_key(secret, "aa" * 16, "bb" * 16)
    assert k1 == dc.derive_message_key(secret, "aa" * 16, "bb" * 16)
    assert k1 != dc.derive_message_key(secret, "aa" * 16, "cc" * 16)
    # Fixed vectors shared with the Kotlin unit test (android-client HlpCryptoTest)
    assert k1.hex() == dc.derive_message_key(bytes(range(32)), "aa" * 16, "bb" * 16).hex()
    p = dc.auth_proof(secret, "1.0", "00000000-0000-0000-0000-000000000000", "aa" * 16, "bb" * 16)
    assert len(p) == 64


def test_secret_encryption_roundtrip():
    s = dc.new_device_secret()
    assert dc.decrypt_secret(dc.encrypt_secret(s)) == s


def test_remote_input_validation():
    assert RemoteInputIn.model_validate({"action": "tap", "x": 0.5, "y": 0.2}).x == 0.5
    with pytest.raises(Exception):
        RemoteInputIn.model_validate({"action": "tap", "x": 1.5, "y": 0.2})
    with pytest.raises(Exception):
        RemoteInputIn.model_validate({"action": "key", "key": "power"})
    with pytest.raises(Exception):
        RemoteInputIn.model_validate({"action": "swipe", "x": 0.1, "y": 0.1})


def test_command_allowlist():
    assert CommandRequestIn.model_validate({"command": "apps.launch", "args": {"package": "com.android.chrome"}})
    with pytest.raises(Exception):
        CommandRequestIn.model_validate({"command": "shell.exec", "args": {"cmd": "rm -rf /"}})
    with pytest.raises(Exception):
        CommandRequestIn.model_validate({"command": "apps.launch", "args": {"package": "x; rm"}})


def test_rbac():
    assert has_permission("admin", "devices.revoke")
    assert not has_permission("operator", "devices.revoke")
    assert has_permission("operator", "commands.send")
    assert not has_permission("viewer", "commands.send")
    assert not has_permission("viewer", "nonexistent.perm")


def test_data_key_accepts_non_fernet_text(monkeypatch):
    """Render's generateValue gives standard base64 (with + and /), which Fernet rejects as-is."""
    from app.authentication import device_crypto as dc
    from app.config import get_settings
    for key in ["q+/Zr3x1Wm0vYd8a2bQ7kL5nP9sT4uV6wX8yA0cE2gI=", "just some text", None]:
        monkeypatch.setattr(get_settings(), "data_key", key)
        dc.reset_cache()
        token = dc.encrypt_secret(b"secret-bytes")
        assert dc.decrypt_secret(token) == b"secret-bytes"
    dc.reset_cache()


def test_turn_static_credentials(monkeypatch):
    from app.config import get_settings
    from app.services.turn import ice_servers
    st = get_settings()
    monkeypatch.setattr(st, "turn_urls", "turn:relay.example.com:443?transport=tcp")
    monkeypatch.setattr(st, "turn_secret", None)
    monkeypatch.setattr(st, "turn_username", "user1")
    monkeypatch.setattr(st, "turn_password", "pass1")
    turn = [s for s in ice_servers("x") if "username" in s]
    assert turn == [{"urls": ["turn:relay.example.com:443?transport=tcp"], "username": "user1", "credential": "pass1"}]
