"""Hashing, tokens and field encryption."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import timedelta
from functools import lru_cache
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from cryptography.fernet import Fernet

from app.config import get_settings
from app.core.errors import Unauthorized
from app.db import utcnow


@lru_cache
def _hasher() -> PasswordHasher:
    if get_settings().env == "test":
        return PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)
    return PasswordHasher()


def hash_secret(value: str) -> str:
    return _hasher().hash(value)


def verify_secret(hashed: str, value: str) -> bool:
    try:
        return _hasher().verify(hashed, value)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def new_token() -> str:
    return secrets.token_urlsafe(32)


def digest(value: str) -> str:
    """Stable hash for opaque tokens stored server side."""
    return hashlib.sha256(value.encode()).hexdigest()


def keyed_hash(value: str) -> str:
    """HMAC used to look up encrypted values such as phone numbers."""
    return hmac.new(get_settings().hmac_key, value.encode(), hashlib.sha256).hexdigest()


@lru_cache
def _fernet() -> Fernet:
    return Fernet(get_settings().fernet_key)


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(value: str) -> str:
    return _fernet().decrypt(value.encode()).decode()


def encode_jwt(claims: dict[str, Any], ttl: timedelta) -> str:
    now = utcnow()
    payload = {**claims, "iat": int(now.timestamp()), "exp": int((now + ttl).timestamp())}
    return jwt.encode(payload, get_settings().jwt_secret.get_secret_value(), algorithm="HS256")


def decode_jwt(token: str) -> dict[str, Any]:
    try:
        return jwt.decode(token, get_settings().jwt_secret.get_secret_value(), algorithms=["HS256"])
    except jwt.PyJWTError as exc:
        raise Unauthorized("Invalid or expired token") from exc
