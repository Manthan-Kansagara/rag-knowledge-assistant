from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.config import Settings, get_settings
from app.core.rate_limit import SlidingWindowRateLimiter
from app.db.session import get_db
from app.models.user import User
from app.schemas.auth import LoginRequest, RegisterRequest, TokenResponse
from app.schemas.user import UserResponse
from app.services import auth_service

router = APIRouter(prefix="/auth", tags=["auth"])

_initial_settings = get_settings()
auth_rate_limiter = SlidingWindowRateLimiter(
    max_requests=_initial_settings.auth_rate_limit_max_requests,
    window_seconds=_initial_settings.auth_rate_limit_window_seconds,
    redis_url=_initial_settings.redis_url,
)
refresh_rate_limiter = SlidingWindowRateLimiter(
    max_requests=_initial_settings.refresh_rate_limit_max_requests,
    window_seconds=_initial_settings.refresh_rate_limit_window_seconds,
    redis_url=_initial_settings.redis_url,
)


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("X-Forwarded-For", "").strip()
    if forwarded:
        return forwarded.split(",")[0].strip()
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def enforce_auth_rate_limit(request: Request) -> None:
    """Rate-limit login and registration attempts per client IP."""
    auth_rate_limiter.check(f"auth:{request.url.path}:{_client_ip(request)}")


def enforce_refresh_rate_limit(request: Request) -> None:
    """Rate-limit refresh attempts separately so reloads do not hit login limits."""
    refresh_rate_limiter.check(f"auth:{request.url.path}:{_client_ip(request)}")


def _set_refresh_cookie(response: Response, raw_token: str, settings: Settings) -> None:
    response.set_cookie(
        key=settings.refresh_cookie_name,
        value=raw_token,
        httponly=True,
        secure=settings.effective_cookie_secure,
        samesite=settings.effective_cookie_samesite,
        path="/api/v1/auth",
        max_age=settings.refresh_token_expire_days * 24 * 60 * 60,
    )


def _clear_refresh_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        key=settings.refresh_cookie_name,
        path="/api/v1/auth",
        httponly=True,
        secure=settings.effective_cookie_secure,
        samesite=settings.effective_cookie_samesite,
    )


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(enforce_auth_rate_limit)],
)
def register(
    payload: RegisterRequest,
    db: Annotated[Session, Depends(get_db)],
) -> UserResponse:
    """Register a new standard user account."""
    user = auth_service.register_user(db, payload)
    return UserResponse.model_validate(user)


@router.post(
    "/login",
    response_model=TokenResponse,
    dependencies=[Depends(enforce_auth_rate_limit)],
)
def login(
    payload: LoginRequest,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> TokenResponse:
    """Authenticate with email and password and set an httpOnly refresh token cookie."""
    token_response, raw_refresh_token = auth_service.login_with_refresh(db, payload, settings)
    _set_refresh_cookie(response, raw_refresh_token, settings)
    return token_response


@router.post(
    "/refresh",
    response_model=TokenResponse,
    dependencies=[Depends(enforce_refresh_rate_limit)],
)
def refresh(
    request: Request,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> TokenResponse:
    """Rotate the refresh token cookie and issue a fresh JWT access token."""
    raw_refresh_token = request.cookies.get(settings.refresh_cookie_name)
    token_response, rotated_refresh_token = auth_service.refresh_session(
        db,
        raw_refresh_token,
        settings,
    )
    _set_refresh_cookie(response, rotated_refresh_token, settings)
    return token_response


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
)
def logout(
    request: Request,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    """Revoke the current refresh token and clear the cookie."""
    raw_refresh_token = request.cookies.get(settings.refresh_cookie_name)
    auth_service.revoke_refresh_token(db, raw_refresh_token)
    _clear_refresh_cookie(response, settings)


@router.get("/me", response_model=UserResponse)
def read_me(
    current_user: Annotated[User, Depends(get_current_user)],
) -> UserResponse:
    """Return the currently authenticated user's profile."""
    return UserResponse.model_validate(current_user)
