import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Query, UploadFile, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_embedder, get_session_factory
from app.core.config import Settings, get_settings
from app.core.rate_limit import SlidingWindowRateLimiter
from app.db.session import get_db
from app.llm.embeddings import Embedder
from app.models.document import DocumentVisibility
from app.models.user import User
from app.schemas.common import PaginatedResponse
from app.schemas.document import DocumentResponse, DocumentVisibilityUpdate
from app.services import document_service
from app.services.ingestion_queue import RedisIngestionQueue
from app.services.ingestion_service import ingest_document

router = APIRouter(prefix="/documents", tags=["documents"])

_initial_settings = get_settings()
upload_rate_limiter = SlidingWindowRateLimiter(
    max_requests=_initial_settings.upload_rate_limit_max_requests,
    window_seconds=_initial_settings.upload_rate_limit_window_seconds,
    redis_url=_initial_settings.redis_url,
)


def enforce_upload_rate_limit(
    current_user: Annotated[User, Depends(get_current_user)],
) -> None:
    """Rate-limit document uploads per authenticated user."""
    upload_rate_limiter.check(f"upload:{current_user.id}")


@router.post(
    "",
    response_model=DocumentResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(enforce_upload_rate_limit)],
)
def upload_document(
    background_tasks: BackgroundTasks,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    embedder: Annotated[Embedder, Depends(get_embedder)],
    session_factory: Annotated[Callable[[], Session], Depends(get_session_factory)],
    file: Annotated[UploadFile, File(...)],
    visibility: Annotated[DocumentVisibility, Form()] = DocumentVisibility.PRIVATE,
    title: Annotated[str | None, Form()] = None,
) -> DocumentResponse:
    """Upload a document and schedule background parsing, chunking, and embedding."""
    upload_dir = Path(settings.upload_dir)
    document = document_service.create_document_upload(
        db=db,
        current_user=current_user,
        file=file,
        visibility=visibility,
        title=title,
        upload_dir=upload_dir,
        max_upload_bytes=settings.max_upload_bytes,
    )
    queue = RedisIngestionQueue.from_settings(settings)
    if queue is not None and queue.enqueue(
        document_id=document.id,
        upload_dir=str(upload_dir),
    ):
        return DocumentResponse.model_validate(document)

    background_tasks.add_task(
        ingest_document,
        document_id=document.id,
        upload_dir=upload_dir,
        settings=settings,
        embedder=embedder,
        session_factory=session_factory,
    )
    return DocumentResponse.model_validate(document)


@router.get("", response_model=PaginatedResponse[DocumentResponse])
def list_documents(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> PaginatedResponse[DocumentResponse]:
    """List documents the authenticated user can access."""
    items, total = document_service.list_documents(
        db=db,
        current_user=current_user,
        limit=limit,
        offset=offset,
    )
    return PaginatedResponse(
        items=[DocumentResponse.model_validate(doc) for doc in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{document_id}", response_model=DocumentResponse)
def get_document(
    document_id: uuid.UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> DocumentResponse:
    """Fetch metadata for one accessible document."""
    document = document_service.get_document(
        db=db,
        document_id=document_id,
        current_user=current_user,
    )
    return DocumentResponse.model_validate(document)


@router.patch("/{document_id}", response_model=DocumentResponse)
def update_document_visibility(
    document_id: uuid.UUID,
    payload: DocumentVisibilityUpdate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> DocumentResponse:
    """Update visibility (private/shared) on a document owned by the user or an admin."""
    document = document_service.update_document_visibility(
        db=db,
        document_id=document_id,
        visibility=payload.visibility,
        current_user=current_user,
    )
    return DocumentResponse.model_validate(document)


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(
    document_id: uuid.UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    """Delete a document, its chunks, and its stored file."""
    document_service.delete_document(
        db=db,
        document_id=document_id,
        current_user=current_user,
        upload_dir=Path(settings.upload_dir),
    )
