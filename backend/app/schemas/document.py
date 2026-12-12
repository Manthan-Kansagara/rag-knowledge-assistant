import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.models.document import DocumentStatus, DocumentVisibility


class DocumentResponse(BaseModel):
    """Public metadata for an uploaded knowledge document."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    owner_id: uuid.UUID
    title: str
    original_filename: str
    file_type: str
    file_size: int
    file_hash: str
    status: DocumentStatus
    error_message: str | None
    visibility: DocumentVisibility
    page_count: int | None
    created_at: datetime
    updated_at: datetime


class DocumentVisibilityUpdate(BaseModel):
    """Payload to switch a document between private and shared visibility."""

    visibility: DocumentVisibility
