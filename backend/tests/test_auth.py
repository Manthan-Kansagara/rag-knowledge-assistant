from datetime import UTC, datetime, timedelta

import jwt
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.security import hash_refresh_token
from app.models.refresh_token import RefreshToken
from app.models.user import User
from app.schemas.auth import LoginRequest
from scripts.seed import DEMO_USERS


def test_register_creates_standard_user_and_hides_password_hash(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "Alice.Smith@Example.com",
            "full_name": "  Alice Smith  ",
            "password": "StrongPassword123",
            "role": "admin",
        },
    )

    assert response.status_code == 201
    body = response.json()
    assert body["email"] == "alice.smith@example.com"
    assert body["full_name"] == "Alice Smith"
    assert body["role"] == "user"
    assert body["is_active"] is True
    assert "password_hash" not in body
    assert "password" not in body


def test_register_duplicate_email_returns_409(client: TestClient, regular_user: User) -> None:
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": regular_user.email.upper(),
            "full_name": "Duplicate User",
            "password": "StrongPassword123",
        },
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "EMAIL_ALREADY_EXISTS"


def test_register_short_password_returns_422(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "short@example.com",
            "full_name": "Short Pass",
            "password": "short",
        },
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_login_returns_token_and_me_returns_current_user(
    client: TestClient,
    regular_user: User,
) -> None:
    login_response = client.post(
        "/api/v1/auth/login",
        json={"email": regular_user.email, "password": "Password123!"},
    )

    assert login_response.status_code == 200
    token_body = login_response.json()
    assert token_body["token_type"] == "bearer"
    token = token_body["access_token"]

    me_response = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert me_response.status_code == 200
    me_body = me_response.json()
    assert me_body["id"] == str(regular_user.id)
    assert me_body["email"] == regular_user.email
    assert me_body["role"] == "user"
    assert "password_hash" not in me_body


def test_login_with_wrong_password_returns_401(client: TestClient, regular_user: User) -> None:
    response = client.post(
        "/api/v1/auth/login",
        json={"email": regular_user.email, "password": "WrongPassword!"},
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_CREDENTIALS"


def test_login_for_inactive_user_returns_403(
    client: TestClient,
    db_session: Session,
    regular_user: User,
) -> None:
    regular_user.is_active = False
    db_session.commit()

    response = client.post(
        "/api/v1/auth/login",
        json={"email": regular_user.email, "password": "Password123!"},
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ACCOUNT_INACTIVE"


def test_me_without_token_returns_401(client: TestClient) -> None:
    response = client.get("/api/v1/auth/me")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "NOT_AUTHENTICATED"


def test_me_with_invalid_token_returns_401(client: TestClient) -> None:
    response = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": "Bearer not-a-real-jwt"},
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_TOKEN"


def test_me_with_expired_token_returns_401(
    client: TestClient,
    regular_user: User,
    test_settings: Settings,
) -> None:
    expired_payload = {
        "sub": str(regular_user.id),
        "role": regular_user.role,
        "exp": datetime.now(UTC) - timedelta(minutes=5),
    }
    expired_token = jwt.encode(
        expired_payload,
        test_settings.jwt_secret,
        algorithm=test_settings.jwt_algorithm,
    )

    response = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {expired_token}"},
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_TOKEN"


def test_me_with_deactivated_user_returns_403(
    client: TestClient,
    db_session: Session,
    regular_user: User,
    user_auth_headers: dict[str, str],
) -> None:
    regular_user.is_active = False
    db_session.commit()

    response = client.get("/api/v1/auth/me", headers=user_auth_headers)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ACCOUNT_INACTIVE"


def test_seed_demo_users_pass_login_validation() -> None:
    for spec in DEMO_USERS:
        parsed = LoginRequest(email=spec.email, password=spec.password)
        assert parsed.email == spec.email


def test_login_sets_httponly_refresh_cookie_and_refresh_rotates_token(
    client: TestClient,
    db_session: Session,
    regular_user: User,
    test_settings: Settings,
) -> None:
    login_response = client.post(
        "/api/v1/auth/login",
        json={"email": regular_user.email, "password": "Password123!"},
    )
    assert login_response.status_code == 200
    cookie_header = login_response.headers.get("set-cookie", "")
    assert f"{test_settings.refresh_cookie_name}=" in cookie_header
    assert "httponly" in cookie_header.lower()
    assert "path=/api/v1/auth" in cookie_header.lower()

    initial_raw = client.cookies.get(test_settings.refresh_cookie_name)
    assert initial_raw is not None

    stored_initial = db_session.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(initial_raw))
    )
    assert stored_initial is not None
    assert stored_initial.user_id == regular_user.id
    assert stored_initial.revoked_at is None

    refresh_response = client.post("/api/v1/auth/refresh")
    assert refresh_response.status_code == 200
    refreshed_body = refresh_response.json()
    assert refreshed_body["token_type"] == "bearer"
    assert refreshed_body["access_token"]

    rotated_raw = client.cookies.get(test_settings.refresh_cookie_name)
    assert rotated_raw is not None
    assert rotated_raw != initial_raw

    db_session.refresh(stored_initial)
    assert stored_initial.revoked_at is not None

    me_response = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {refreshed_body['access_token']}"},
    )
    assert me_response.status_code == 200
    assert me_response.json()["id"] == str(regular_user.id)


def test_reusing_rotated_refresh_token_returns_401_and_revokes_active_tokens(
    client: TestClient,
    regular_user: User,
    test_settings: Settings,
) -> None:
    login_response = client.post(
        "/api/v1/auth/login",
        json={"email": regular_user.email, "password": "Password123!"},
    )
    assert login_response.status_code == 200
    stale_token = client.cookies.get(test_settings.refresh_cookie_name)
    assert stale_token is not None

    rotate_response = client.post("/api/v1/auth/refresh")
    assert rotate_response.status_code == 200
    newest_token = client.cookies.get(test_settings.refresh_cookie_name)
    assert newest_token is not None

    # Reusing the previously rotated token must fail AND revoke the newer token as well.
    client.cookies.set(test_settings.refresh_cookie_name, stale_token)
    reuse_response = client.post("/api/v1/auth/refresh")
    assert reuse_response.status_code == 401
    assert reuse_response.json()["error"]["code"] == "INVALID_REFRESH_TOKEN"

    client.cookies.set(test_settings.refresh_cookie_name, newest_token)
    follow_up = client.post("/api/v1/auth/refresh")
    assert follow_up.status_code == 401
    assert follow_up.json()["error"]["code"] == "INVALID_REFRESH_TOKEN"


def test_logout_revokes_refresh_token_and_clears_cookie(
    client: TestClient,
    db_session: Session,
    regular_user: User,
    test_settings: Settings,
) -> None:
    login_response = client.post(
        "/api/v1/auth/login",
        json={"email": regular_user.email, "password": "Password123!"},
    )
    assert login_response.status_code == 200
    raw_token = client.cookies.get(test_settings.refresh_cookie_name)
    assert raw_token is not None

    logout_response = client.post("/api/v1/auth/logout")
    assert logout_response.status_code == 204
    assert "max-age=0" in logout_response.headers.get("set-cookie", "").lower()

    stored = db_session.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(raw_token))
    )
    assert stored is not None
    db_session.refresh(stored)
    assert stored.revoked_at is not None

    client.cookies.set(test_settings.refresh_cookie_name, raw_token)
    refresh_after_logout = client.post("/api/v1/auth/refresh")
    assert refresh_after_logout.status_code == 401
    assert refresh_after_logout.json()["error"]["code"] == "INVALID_REFRESH_TOKEN"


def test_refresh_rejects_missing_expired_and_inactive_user_tokens(
    client: TestClient,
    db_session: Session,
    regular_user: User,
    test_settings: Settings,
) -> None:
    missing_response = client.post("/api/v1/auth/refresh")
    assert missing_response.status_code == 401
    assert missing_response.json()["error"]["code"] == "INVALID_REFRESH_TOKEN"

    client.post(
        "/api/v1/auth/login",
        json={"email": regular_user.email, "password": "Password123!"},
    )
    raw_token = client.cookies.get(test_settings.refresh_cookie_name)
    assert raw_token is not None

    stored = db_session.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(raw_token))
    )
    assert stored is not None
    stored.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    db_session.commit()

    expired_response = client.post("/api/v1/auth/refresh")
    assert expired_response.status_code == 401
    assert expired_response.json()["error"]["code"] == "INVALID_REFRESH_TOKEN"

    client.cookies.clear()
    client.post(
        "/api/v1/auth/login",
        json={"email": regular_user.email, "password": "Password123!"},
    )
    regular_user.is_active = False
    db_session.commit()

    inactive_response = client.post("/api/v1/auth/refresh")
    assert inactive_response.status_code == 403
    assert inactive_response.json()["error"]["code"] == "ACCOUNT_INACTIVE"


def test_refresh_allows_more_than_ten_consecutive_rotations(
    client: TestClient,
    regular_user: User,
) -> None:
    login_response = client.post(
        "/api/v1/auth/login",
        json={"email": regular_user.email, "password": "Password123!"},
    )
    assert login_response.status_code == 200

    for _ in range(12):
        refresh_response = client.post("/api/v1/auth/refresh")
        assert refresh_response.status_code == 200
