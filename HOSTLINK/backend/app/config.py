"""Runtime configuration, loaded from environment variables (prefix HOSTLINK_)."""
from __future__ import annotations

import os
import secrets
from functools import lru_cache

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="HOSTLINK_", env_file=".env", extra="ignore")

    env: str = "development"
    # Public base URL clients use, e.g. https://hostlink.example.com
    public_url: str = "http://localhost:8000"

    database_url: str = "sqlite+aiosqlite:///./hostlink.db"
    redis_url: str | None = None

    # Used to sign admin JWTs. MUST be set in production.
    jwt_secret: str = Field(default_factory=lambda: secrets.token_urlsafe(48))
    jwt_ttl_minutes: int = 480
    # Fernet key (urlsafe base64, 32 bytes) used to encrypt device secrets at rest.
    # MUST be set in production, otherwise devices must re-pair after a restart.
    data_key: str | None = None

    pairing_ttl_seconds: int = 600
    session_max_minutes: int = 60
    session_request_timeout_seconds: int = 60
    command_timeout_seconds: int = 30

    heartbeat_interval_seconds: int = 25
    heartbeat_grace_seconds: int = 75
    clock_skew_seconds: int = 300

    # Rate limits (requests per window)
    login_rate: int = 10
    login_window_seconds: int = 300
    register_rate: int = 10
    register_window_seconds: int = 600
    api_rate: int = 300
    api_window_seconds: int = 60
    device_msg_rate: int = 200
    device_msg_window_seconds: int = 10

    file_storage_dir: str = "./data/files"
    max_file_bytes: int = 200 * 1024 * 1024

    # TURN (coturn with use-auth-secret)
    turn_urls: str = ""  # comma separated, e.g. "turn:turn.example.com:3478,turns:turn.example.com:5349"
    turn_secret: str | None = None
    # Or fixed credentials from a hosted TURN service (used when turn_secret is not set).
    turn_username: str | None = None
    turn_password: str | None = None
    turn_ttl_seconds: int = 3600
    stun_urls: str = "stun:stun.l.google.com:19302"

    cors_origins: str = "http://localhost:5173"
    # Only enable behind a reverse proxy that overwrites X-Forwarded-For (Caddy does by default).
    trust_proxy_headers: bool = False

    bootstrap_admin_user: str | None = None
    bootstrap_admin_password: str | None = None

    # If set, the backend also serves the built dashboard from this folder (single-service hosting).
    dashboard_dir: str | None = None

    log_level: str = "INFO"
    log_json: bool = False

    @model_validator(mode="after")
    def _render_defaults(self) -> "Settings":
        # On Render.com, use the service's own https URL unless HOSTLINK_PUBLIC_URL is set.
        render_url = os.environ.get("RENDER_EXTERNAL_URL")
        if render_url and "HOSTLINK_PUBLIC_URL" not in os.environ:
            self.public_url = render_url.rstrip("/")
        return self

    @property
    def is_production(self) -> bool:
        return self.env.lower() == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()
