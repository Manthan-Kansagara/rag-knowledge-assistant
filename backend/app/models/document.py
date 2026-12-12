import uuid
from enum import StrEnum

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampUUIDMixin
from app.models.user import User


class DocumentStatus(StrEnum):
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"


class DocumentVisibility(StrEnum):
    PRIVATE = "private"
    SHARED = "shared"


class Document(TimestampUUIDMixin, Base):
    """Uploaded knowledge document metadata and ingestion status."""

    __tablename__ = "documents"
    __table_args__ = (
        CheckConstraint(
            "status IN ('processing', 'ready', 'failed')",
            name="ck_documents_status",
        ),
        CheckConstraint(
            "visibility IN ('private', 'shared')",
            name="ck_documents_visibility",
        ),
        CheckConstraint("file_size > 0", name="ck_documents_file_size_positive"),
        Index("ix_documents_owner_id", "owner_id"),
        Index("ix_documents_visibility_status", "visibility", "status"),
        Index("ix_documents_owner_file_hash", "owner_id", "file_hash"),
    )

    owner_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    stored_filename: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    file_type: Mapped[str] = mapped_column(String(20), nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    file_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=DocumentStatus.PROCESSING.value,
        server_default=DocumentStatus.PROCESSING.value,
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    visibility: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=DocumentVisibility.PRIVATE.value,
        server_default=DocumentVisibility.PRIVATE.value,
    )
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)

    owner: Mapped[User] = relationship("User", foreign_keys=[owner_id])
