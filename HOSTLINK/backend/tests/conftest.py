"""Spins up a real uvicorn server (sqlite) on a free port for end-to-end tests."""
from __future__ import annotations

import os
import socket
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.fixture(scope="session")
def server(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("hl")
    port = _free_port()
    from cryptography.fernet import Fernet

    os.environ.update({
        "HOSTLINK_DATABASE_URL": os.environ.get("TEST_DATABASE_URL", f"sqlite+aiosqlite:///{tmp}/test.db"),
        "HOSTLINK_PUBLIC_URL": f"http://127.0.0.1:{port}",
        "HOSTLINK_DATA_KEY": Fernet.generate_key().decode(),
        "HOSTLINK_JWT_SECRET": "x" * 48,
        "HOSTLINK_BOOTSTRAP_ADMIN_USER": "admin",
        "HOSTLINK_BOOTSTRAP_ADMIN_PASSWORD": "admin-password-123",
        "HOSTLINK_FILE_STORAGE_DIR": str(tmp / "files"),
        "HOSTLINK_COMMAND_TIMEOUT_SECONDS": "3",
        "HOSTLINK_SESSION_REQUEST_TIMEOUT_SECONDS": "30",
        "HOSTLINK_LOGIN_RATE": "50",
        "HOSTLINK_REGISTER_RATE": "100",
        "HOSTLINK_TURN_URLS": "turn:turn.test:3478",
        "HOSTLINK_TURN_SECRET": "turnsecret",
    })
    from app.config import get_settings

    get_settings.cache_clear()
    import uvicorn

    from app.main import create_app

    config = uvicorn.Config(create_app(), host="127.0.0.1", port=port, log_level="warning", ws="websockets-sansio")
    srv = uvicorn.Server(config)
    th = threading.Thread(target=srv.run, daemon=True)
    th.start()
    base = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            if httpx.get(base + "/healthz").status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.05)
    yield base
    srv.should_exit = True
    th.join(5)


@pytest.fixture
def admin_token(server):
    r = httpx.post(server + "/api/v1/auth/login", json={"username": "admin", "password": "admin-password-123"})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def paired_device(server, admin_token):
    r = httpx.post(server + "/api/v1/pairing", json={"label": "test"}, headers=auth(admin_token))
    assert r.status_code == 201, r.text
    token = r.json()["token"]
    r = httpx.post(server + "/api/v1/devices/register", json={
        "pairing_token": token, "name": "Test Phone", "model": "Pixel", "android_version": "14", "sdk_int": 34})
    assert r.status_code == 201, r.text
    return r.json()
