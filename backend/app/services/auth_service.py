import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError
from app.core.security import (
    create_access_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    verify_password,
)
from app.models.refresh_token import RefreshToken
from app.models.user import User, UserRole
from app.schemas.auth import LoginRequest, RegisterRequest, TokenResponse


def register_user(db: Session, payload: RegisterRequest) -> User:
    """Register a new standard user account."""
    normalized_email = str(payload.email).strip().lower()
    existing = db.scalar(select(User).where(User.email == normalized_email))
    if existing is not None:
        raise AppError(
            status_code=409,
            code="EMAIL_ALREADY_EXISTS",
            message="An account with this email already exists.",
        )

    user = User(
        email=normalized_email,
        full_name=payload.full_name,
        password_hash=hash_password(payload.password),
        # Public registration always creates a normal user; admins come from seed/CLI actions.
        role=UserRole.USER.value,
        is_active=True,
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise AppError(
            status_code=409,
            code="EMAIL_ALREADY_EXISTS",
            message="An account with this email already exists.",
        ) from exc

    db.refresh(user)
    return user


def _verify_active_user(db: Session, payload: LoginRequest) -> User:
    normalized_email = str(payload.email).strip().lower()
    user = db.scalar(select(User).where(User.email == normalized_email))

    if user is None or not verify_password(payload.password, user.password_hash):
        raise AppError(
            status_code=401,
            code="INVALID_CREDENTIALS",
            message="Invalid email or password.",
        )

    if not user.is_active:
        raise AppError(
            status_code=403,
            code="ACCOUNT_INACTIVE",
            message="This account is inactive.",
        )
    return user


def _create_refresh_token_record(db: Session, user_id: uuid.UUID, settings: Settings) -> str:
    raw_token = generate_refresh_token()
    expires_at = datetime.now(UTC) + timedelta(days=settings.refresh_token_expire_days)
    db.add(
        RefreshToken(
            user_id=user_id,
            token_hash=hash_refresh_token(raw_token),
            expires_at=expires_at,
        )
    )
    return raw_token


def login_with_refresh(
    db: Session,
    payload: LoginRequest,
    settings: Settings,
) -> tuple[TokenResponse, str]:
    """Verify credentials and issue an access token paired with a stored refresh token."""
    user = _verify_active_user(db, payload)
    raw_refresh_token = _create_refresh_token_record(db, user.id, settings)
    db.commit()
    access_token = create_access_token(
        subject=str(user.id),
        role=user.role,
        settings=settings,
    )
    return TokenResponse(access_token=access_token), raw_refresh_token


def refresh_session(
    db: Session,
    raw_refresh_token: str | None,
    settings: Settings,
) -> tuple[TokenResponse, str]:
    """Validate and rotate an opaque refresh token, returning a fresh access token pair."""
    if not raw_refresh_token:
        raise AppError(
            status_code=401,
            code="INVALID_REFRESH_TOKEN",
            message="Refresh token is missing or invalid.",
        )

    token_row = db.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(raw_refresh_token))
    )
    if token_row is None:
        raise AppError(
            status_code=401,
            code="INVALID_REFRESH_TOKEN",
            message="Refresh token is missing or invalid.",
        )

    now = datetime.now(UTC)
    if token_row.revoked_at is not None:
        # Presenting a revoked token indicates replay or reuse; revoke all active tokens for safety.
        db.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == token_row.user_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        db.commit()
        raise AppError(
            status_code=401,
            code="INVALID_REFRESH_TOKEN",
            message="Refresh token is invalid or expired.",
        )

    if token_row.expires_at <= now:
        token_row.revoked_at = now
        db.commit()
        raise AppError(
            status_code=401,
            code="INVALID_REFRESH_TOKEN",
            message="Refresh token is invalid or expired.",
        )

    user = db.get(User, token_row.user_id)
    if user is None:
        token_row.revoked_at = now
        db.commit()
        raise AppError(
            status_code=401,
            code="INVALID_REFRESH_TOKEN",
            message="Refresh token is invalid or expired.",
        )

    if not user.is_active:
        token_row.revoked_at = now
        db.commit()
        raise AppError(
            status_code=403,
            code="ACCOUNT_INACTIVE",
            message="This account is inactive.",
        )

    token_row.revoked_at = now
    new_raw_token = _create_refresh_token_record(db, user.id, settings)
    db.commit()

    access_token = create_access_token(
        subject=str(user.id),
        role=user.role,
        settings=settings,
    )
    return TokenResponse(access_token=access_token), new_raw_token


def revoke_refresh_token(db: Session, raw_refresh_token: str | None) -> None:
    """Revoke a refresh token if present and active (idempotent for logout)."""
    if not raw_refresh_token:
        return

    token_row = db.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(raw_refresh_token))
    )
    if token_row is not None and token_row.revoked_at is None:
        token_row.revoked_at = datetime.now(UTC)
        db.commit()


def get_user_by_id(db: Session, user_id: uuid.UUID) -> User | None:
    """Fetch a user by primary key."""
    return db.get(User, user_id)
