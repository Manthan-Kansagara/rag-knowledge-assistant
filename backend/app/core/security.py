import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from pwdlib import PasswordHash

from app.core.config import Settings
from app.core.errors import AppError

# Argon2id is the recommended password hashing algorithm in pwdlib.
password_hasher = PasswordHash.recommended()


def hash_password(password: str) -> str:
    """Hash a plaintext password using Argon2."""
    return password_hasher.hash(password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored Argon2 hash."""
    return password_hasher.verify(plain_password, password_hash)


def create_access_token(*, subject: str, role: str, settings: Settings) -> str:
    """Create a signed, short-lived JWT access token."""
    now = datetime.now(UTC)
    expire = now + timedelta(minutes=settings.access_token_expire_minutes)
    payload = {
        "sub": subject,
        "role": role,
        "iat": now,
        "exp": expire,
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str, settings: Settings) -> dict[str, Any]:
    """Decode and validate a JWT access token."""
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
            options={"require": ["exp", "sub"]},
        )
    except jwt.InvalidTokenError as exc:
        raise AppError(
            status_code=401,
            code="INVALID_TOKEN",
            message="Invalid or expired access token.",
        ) from exc

    if not isinstance(payload, dict):
        raise AppError(
            status_code=401,
            code="INVALID_TOKEN",
            message="Invalid or expired access token.",
        )
    return payload


def generate_refresh_token() -> str:
    """Create a cryptographically random opaque refresh token."""
    return secrets.token_urlsafe(48)


def hash_refresh_token(raw_token: str) -> str:
    """Hash a raw refresh token with SHA-256 before storing or querying."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
