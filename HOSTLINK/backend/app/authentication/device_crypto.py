"""Device credential handling.

* Each device gets a 256-bit random secret at registration.
* The server keeps it encrypted at rest with Fernet (AES-128-CBC + HMAC-SHA256, from `cryptography`).
* WebSocket authentication is a challenge/response: proof = HMAC-SHA256(secret, "HLP-AUTH|v|device_id|client_nonce|server_nonce").
* After auth both sides derive a per-connection message key with HKDF-SHA256 and MAC every frame.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import secrets

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from ..config import get_settings

log = logging.getLogger("hostlink.crypto")

_fernet: Fernet | None = None


def _get_fernet() -> Fernet:
    global _fernet
    if _fernet is None:
        key = get_settings().data_key
        if not key:
            if get_settings().is_production:
                raise RuntimeError("HOSTLINK_DATA_KEY must be set in production")
            log.warning("HOSTLINK_DATA_KEY not set: generating an ephemeral key (devices must re-pair after restart)")
            key = Fernet.generate_key().decode()
        _fernet = Fernet(_normalise_key(key))
    return _fernet


def _normalise_key(key: str) -> bytes:
    """Accept a proper Fernet key, or any other secret text (e.g. a hosting provider's generated
    value in standard base64): the latter is turned into a Fernet key with SHA-256."""
    try:
        Fernet(key.encode())
        return key.encode()
    except ValueError:
        return base64.urlsafe_b64encode(hashlib.sha256(key.encode()).digest())


def reset_cache() -> None:
    global _fernet
    _fernet = None


def new_device_secret() -> bytes:
    return secrets.token_bytes(32)


def encrypt_secret(secret: bytes) -> str:
    return _get_fernet().encrypt(secret).decode()


def decrypt_secret(token: str) -> bytes:
    try:
        return _get_fernet().decrypt(token.encode())
    except InvalidToken as e:
        raise ValueError("cannot decrypt device secret (wrong HOSTLINK_DATA_KEY?)") from e


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def unb64(data: str) -> bytes:
    return base64.b64decode(data.encode(), validate=True)


def auth_proof(secret: bytes, version: str, device_id: str, client_nonce: str, server_nonce: str) -> str:
    msg = f"HLP-AUTH|{version}|{device_id}|{client_nonce}|{server_nonce}".encode()
    return hmac.new(secret, msg, hashlib.sha256).hexdigest()


def server_proof(secret: bytes, version: str, device_id: str, client_nonce: str, server_nonce: str) -> str:
    """Proof the server knows the secret too (mutual authentication)."""
    msg = f"HLP-SERVER|{version}|{device_id}|{client_nonce}|{server_nonce}".encode()
    return hmac.new(secret, msg, hashlib.sha256).hexdigest()


def derive_message_key(secret: bytes, client_nonce: str, server_nonce: str) -> bytes:
    hkdf = HKDF(algorithm=hashes.SHA256(), length=32, salt=(server_nonce + client_nonce).encode(), info=b"HLP-v1 message key")
    return hkdf.derive(secret)


def mac(key: bytes, body: str) -> str:
    return hmac.new(key, body.encode(), hashlib.sha256).hexdigest()


def mac_ok(key: bytes, body: str, tag: str) -> bool:
    return hmac.compare_digest(mac(key, body), tag or "")
