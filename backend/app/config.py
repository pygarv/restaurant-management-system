"""Application settings, read from RMS_* environment variables."""

from __future__ import annotations

import base64
import hashlib
from functools import lru_cache
from typing import Literal

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_DEV_SECRET = "dev-only-secret-change-before-any-real-use"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="RMS_", env_file=".env", extra="ignore")

    env: Literal["dev", "test", "prod"] = "dev"
    database_url: str = "postgresql+asyncpg://rms:rms@localhost:55432/rms"
    redis_url: str | None = None

    jwt_secret: SecretStr = SecretStr(_DEV_SECRET)
    access_ttl_minutes: int = 15
    refresh_ttl_days: int = 30
    guest_ttl_hours: int = 8
    cookie_secure: bool = False
    # Fernet key for phone numbers at rest. Derived from the JWT secret in dev and test only.
    encryption_key: SecretStr | None = None
    # Key for the keyed hash used to look up phone numbers.
    hash_key: SecretStr | None = None

    cors_origins: list[str] = ["http://localhost:5173", "http://localhost:5174"]
    public_base_url: str = "http://localhost:5173"
    default_timezone: str = "Asia/Kolkata"

    media_dir: str = "media"
    media_base_url: str = "http://localhost:8000/media"
    s3_bucket: str | None = None
    s3_region: str = "ap-south-1"

    max_failed_logins: int = 5
    lockout_minutes: int = 10

    payment_provider: str = "sandbox"
    payment_webhook_secret: SecretStr = SecretStr("sandbox-webhook-secret")

    whatsapp_provider: Literal["console", "cloud"] = "console"
    whatsapp_token: SecretStr | None = None
    whatsapp_phone_id: str | None = None
    whatsapp_app_secret: SecretStr | None = None
    whatsapp_verify_token: str = "dev-verify-token"
    whatsapp_graph_version: str = "v21.0"

    llm_base_url: str | None = None
    llm_model: str = "gpt-4o-mini"
    llm_api_key: SecretStr | None = None

    @model_validator(mode="after")
    def _check_prod(self) -> Settings:
        if self.env == "prod":
            missing = [
                name
                for name, value in {
                    "jwt_secret": self.jwt_secret.get_secret_value() != _DEV_SECRET,
                    "encryption_key": self.encryption_key is not None,
                    "hash_key": self.hash_key is not None,
                    "redis_url": self.redis_url is not None,
                }.items()
                if not value
            ]
            if missing:
                raise ValueError(f"RMS_ENV=prod requires real values for: {', '.join(missing)}")
        return self

    @property
    def fernet_key(self) -> bytes:
        if self.encryption_key is not None:
            return self.encryption_key.get_secret_value().encode()
        digest = hashlib.sha256(b"enc:" + self.jwt_secret.get_secret_value().encode()).digest()
        return base64.urlsafe_b64encode(digest)

    @property
    def hmac_key(self) -> bytes:
        if self.hash_key is not None:
            return self.hash_key.get_secret_value().encode()
        return hashlib.sha256(b"hash:" + self.jwt_secret.get_secret_value().encode()).digest()


@lru_cache
def get_settings() -> Settings:
    return Settings()
