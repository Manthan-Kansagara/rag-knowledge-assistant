from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.core.config import Settings, validate_startup_settings
from app.db.session import get_db
from app.main import create_app


def test_root_returns_service_info_and_request_id(client: TestClient) -> None:
    response = client.get("/")

    assert response.status_code == 200
    assert response.json() == {"service": "RAG Knowledge Assistant", "version": "0.1.0"}
    assert "X-Request-ID" in response.headers
    assert len(response.headers["X-Request-ID"]) > 0


def test_request_id_header_is_echoed_when_provided(client: TestClient) -> None:
    response = client.get("/", headers={"X-Request-ID": "trace-abc-123"})

    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == "trace-abc-123"


def test_health_check_returns_ok_when_database_is_reachable(client: TestClient) -> None:
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


def test_health_check_returns_503_when_database_is_unavailable() -> None:
    app = create_app(
        settings=Settings(
            app_env="test",
            debug=False,
            database_url="postgresql+psycopg://postgres:postgres@localhost:5435/rag_assistant_test",
        )
    )

    class BrokenSession:
        def execute(self, *_args: object, **_kwargs: object) -> None:
            raise OperationalError("SELECT 1", {}, Exception("connection refused"))

    def override_broken_db() -> Generator[BrokenSession, None, None]:
        yield BrokenSession()

    app.dependency_overrides[get_db] = override_broken_db  # type: ignore[assignment]
    with TestClient(app) as test_client:
        response = test_client.get("/api/v1/health")

    assert response.status_code == 503
    assert response.json() == {
        "error": {
            "code": "DEPENDENCY_UNAVAILABLE",
            "message": "Database is unavailable.",
            "details": None,
        }
    }


def test_unknown_route_returns_standard_error_format(client: TestClient) -> None:
    response = client.get("/api/v1/unknown-endpoint")

    assert response.status_code == 404
    body = response.json()
    assert set(body.keys()) == {"error"}
    assert body["error"]["code"] == "NOT_FOUND"
    assert isinstance(body["error"]["message"], str)
    assert body["error"]["details"] is None


def test_startup_validation_rejects_debug_in_production() -> None:
    bad_settings = Settings(
        app_env="production",
        debug=True,
        database_url="postgresql+psycopg://app:secret@db.example.com:5432/rag_assistant",
    )

    with pytest.raises(RuntimeError, match="DEBUG must be false"):
        validate_startup_settings(bad_settings)
