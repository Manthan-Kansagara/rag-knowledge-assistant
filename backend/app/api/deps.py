import uuid
from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.core.observability import build_tracing_recorder
from app.core.security import decode_access_token
from app.db.session import SessionLocal, get_db
from app.llm.base import LLMClient
from app.llm.embeddings import Embedder, OpenAIEmbedder
from app.llm.provider import OpenAICompatibleLLMClient
from app.llm.traced import TracedEmbedder, TracedLLMClient
from app.models.user import User, UserRole
from app.services.auth_service import get_user_by_id
from app.services.reranker_service import Reranker, build_reranker

# auto_error=False lets our global AppError handler return a consistent 401 JSON body.
bearer_scheme = HTTPBearer(auto_error=False)


def get_current_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> User:
    """Validate the Bearer JWT and return the active authenticated user."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AppError(
            status_code=401,
            code="NOT_AUTHENTICATED",
            message="Authentication credentials were not provided.",
        )

    payload = decode_access_token(credentials.credentials, settings)
    subject = payload.get("sub")
    if not isinstance(subject, str):
        raise AppError(
            status_code=401,
            code="INVALID_TOKEN",
            message="Invalid or expired access token.",
        )

    try:
        user_id = uuid.UUID(subject)
    except ValueError as exc:
        raise AppError(
            status_code=401,
            code="INVALID_TOKEN",
            message="Invalid or expired access token.",
        ) from exc

    user = get_user_by_id(db, user_id)
    if user is None:
        raise AppError(
            status_code=401,
            code="INVALID_TOKEN",
            message="Invalid or expired access token.",
        )

    if not user.is_active:
        raise AppError(
            status_code=403,
            code="ACCOUNT_INACTIVE",
            message="This account is inactive.",
        )

    # Store only user_id (never email) so request logs stay free of PII.
    request.state.user_id = str(user.id)
    return user


def require_admin(
    current_user: Annotated[User, Depends(get_current_user)],
) -> User:
    """Require an authenticated admin user."""
    if current_user.role != UserRole.ADMIN.value:
        raise AppError(
            status_code=403,
            code="FORBIDDEN",
            message="Admin privileges are required.",
        )
    return current_user


def get_session_factory() -> Callable[[], Session]:
    """Return a factory creating independent DB sessions for background tasks."""
    return SessionLocal


def get_embedder(settings: Annotated[Settings, Depends(get_settings)]) -> Embedder:
    """Build the configured text embedding provider with optional Langfuse tracing."""
    embedder = OpenAIEmbedder(
        base_url=settings.embedding_base_url,
        api_key=settings.embedding_api_key,
        model=settings.embedding_model,
        dimension=settings.embedding_dimension,
    )
    return TracedEmbedder(embedder, tracer=build_tracing_recorder(settings))


def get_llm_client(settings: Annotated[Settings, Depends(get_settings)]) -> LLMClient:
    """Build the configured chat completion LLM provider with optional Langfuse tracing."""
    client = OpenAICompatibleLLMClient(
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key,
        model=settings.llm_model,
    )
    return TracedLLMClient(
        client,
        tracer=build_tracing_recorder(settings),
        fallback_model_name=settings.llm_model,
    )


def get_reranker(settings: Annotated[Settings, Depends(get_settings)]) -> Reranker:
    """Build the configured cross-encoder reranker (FlashRank or NoOp)."""
    return build_reranker(settings)
