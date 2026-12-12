import os
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session, sessionmaker

import app.models  # noqa: F401
from app.api.auth import auth_rate_limiter, refresh_rate_limiter
from app.core.config import Settings
from app.core.security import create_access_token, hash_password
from app.db.base import Base
from app.db.session import get_db
from app.main import create_app
from app.models.user import User, UserRole

TEST_DATABASE_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://postgres:postgres@localhost:5435/rag_assistant_test",
)


@pytest.fixture(scope="session")
def test_settings(tmp_path_factory: pytest.TempPathFactory) -> Settings:
    upload_dir = tmp_path_factory.mktemp("uploads")
    return Settings(
        app_env="test",
        debug=False,
        database_url=TEST_DATABASE_URL,
        jwt_secret="test-only-jwt-secret-minimum-32-bytes-long",
        jwt_algorithm="HS256",
        access_token_expire_minutes=30,
        upload_dir=str(upload_dir),
    )


@pytest.fixture(scope="session")
def test_engine() -> Generator[Engine, None, None]:
    engine = create_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield engine
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


@pytest.fixture(autouse=True)
def reset_rate_limiters() -> Generator[None, None, None]:
    auth_rate_limiter.reset()
    refresh_rate_limiter.reset()
    yield
    auth_rate_limiter.reset()
    refresh_rate_limiter.reset()


@pytest.fixture
def db_session(test_engine: Engine) -> Generator[Session, None, None]:
    connection = test_engine.connect()
    transaction = connection.begin()
    # create_savepoint lets service code call db.commit() without ending the outer test transaction.
    testing_session_local = sessionmaker(
        bind=connection,
        autocommit=False,
        autoflush=False,
        expire_on_commit=False,
        join_transaction_mode="create_savepoint",
    )
    session = testing_session_local()
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


@pytest.fixture
def client(db_session: Session, test_settings: Settings) -> Generator[TestClient, None, None]:
    app = create_app(settings=test_settings)

    def override_get_db() -> Generator[Session, None, None]:
        yield db_session

    def override_get_settings() -> Settings:
        return test_settings

    from app.core.config import get_settings

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_settings] = override_get_settings
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def regular_user(db_session: Session) -> User:
    user = User(
        email="user@example.com",
        full_name="Regular User",
        password_hash=hash_password("Password123!"),
        role=UserRole.USER.value,
        is_active=True,
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


@pytest.fixture
def admin_user(db_session: Session) -> User:
    user = User(
        email="admin@example.com",
        full_name="Admin User",
        password_hash=hash_password("AdminPassword123!"),
        role=UserRole.ADMIN.value,
        is_active=True,
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


@pytest.fixture
def user_auth_headers(regular_user: User, test_settings: Settings) -> dict[str, str]:
    token = create_access_token(
        subject=str(regular_user.id),
        role=regular_user.role,
        settings=test_settings,
    )
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def admin_auth_headers(admin_user: User, test_settings: Settings) -> dict[str, str]:
    token = create_access_token(
        subject=str(admin_user.id),
        role=admin_user.role,
        settings=test_settings,
    )
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def second_user(db_session: Session) -> User:
    user = User(
        email="other@example.com",
        full_name="Other User",
        password_hash=hash_password("Password123!"),
        role=UserRole.USER.value,
        is_active=True,
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


@pytest.fixture
def second_user_auth_headers(second_user: User, test_settings: Settings) -> dict[str, str]:
    token = create_access_token(
        subject=str(second_user.id),
        role=second_user.role,
        settings=test_settings,
    )
    return {"Authorization": f"Bearer {token}"}
