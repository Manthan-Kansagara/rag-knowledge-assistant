from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.core.logging import get_logger
from app.db.session import get_db

logger = get_logger("app.health")

root_router = APIRouter(tags=["meta"])
health_router = APIRouter(tags=["health"])


class ServiceInfoResponse(BaseModel):
    service: str
    version: str


class HealthResponse(BaseModel):
    status: str
    database: str


@root_router.get("/", response_model=ServiceInfoResponse)
def read_root(settings: Annotated[Settings, Depends(get_settings)]) -> ServiceInfoResponse:
    """Return basic service metadata."""
    return ServiceInfoResponse(service=settings.app_name, version=settings.app_version)


@health_router.get("/health", response_model=HealthResponse)
def read_health(db: Annotated[Session, Depends(get_db)]) -> HealthResponse:
    """Verify the API and database connection are healthy."""
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        logger.warning("Health check failed: database unreachable (%s)", type(exc).__name__)
        raise AppError(
            status_code=503,
            code="DEPENDENCY_UNAVAILABLE",
            message="Database is unavailable.",
        ) from exc

    return HealthResponse(status="ok", database="ok")
