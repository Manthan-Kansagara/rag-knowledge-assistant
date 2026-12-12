import uuid
from dataclasses import dataclass
from pathlib import Path

from fastapi import UploadFile
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models.document import Document, DocumentStatus, DocumentVisibility
from app.models.user import User, UserRole
from app.services.storage_service import delete_stored_file, resolve_upload_path, save_upload


@dataclass(frozen=True)
class AllowedFileSpec:
    allowed_mimes: frozenset[str]
    magic_prefix: bytes | None = None
    is_text: bool = False


ALLOWED_FILE_SPECS: dict[str, AllowedFileSpec] = {
    "pdf": AllowedFileSpec(
        allowed_mimes=frozenset({"application/pdf"}),
        magic_prefix=b"%PDF-",
    ),
    "docx": AllowedFileSpec(
        allowed_mimes=frozenset(
            {
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                "application/zip",
            }
        ),
        magic_prefix=b"PK\x03\x04",
    ),
    "txt": AllowedFileSpec(
        allowed_mimes=frozenset({"text/plain", "application/octet-stream"}),
        is_text=True,
    ),
    "md": AllowedFileSpec(
        allowed_mimes=frozenset(
            {"text/markdown", "text/x-markdown", "text/plain", "application/octet-stream"}
        ),
        is_text=True,
    ),
}


def _sanitize_original_filename(raw_name: str | None) -> str:
    candidate = Path(raw_name or "").name.strip()
    if not candidate:
        raise AppError(
            status_code=400,
            code="INVALID_FILENAME",
            message="Filename is required.",
        )
    return candidate[:255]


def _resolve_title(title: str | None, safe_filename: str) -> str:
    if title is not None:
        cleaned = title.strip()
        if cleaned:
            return cleaned[:255]
    stem = Path(safe_filename).stem.strip()
    return (stem or "Untitled Document")[:255]


def _validate_file_type(file: UploadFile, safe_filename: str) -> tuple[str, AllowedFileSpec]:
    ext = Path(safe_filename).suffix.lower().lstrip(".")
    spec = ALLOWED_FILE_SPECS.get(ext)
    if spec is None:
        raise AppError(
            status_code=400,
            code="UNSUPPORTED_FILE_TYPE",
            message="Supported file types are: pdf, docx, txt, md.",
        )

    mime = (file.content_type or "").split(";")[0].strip().lower()
    if mime not in spec.allowed_mimes:
        raise AppError(
            status_code=400,
            code="UNSUPPORTED_FILE_TYPE",
            message=f"Content type '{mime or 'unknown'}' is not allowed for .{ext} files.",
        )

    if spec.magic_prefix is not None:
        header = file.file.read(len(spec.magic_prefix))
        file.file.seek(0)
        if not header.startswith(spec.magic_prefix):
            raise AppError(
                status_code=400,
                code="UNSUPPORTED_FILE_TYPE",
                message=f"File contents do not match .{ext} format.",
            )

    return ext, spec


def _validate_utf8_text(file_path: Path) -> None:
    raw = file_path.read_bytes()
    if b"\x00" in raw:
        raise AppError(
            status_code=400,
            code="UNSUPPORTED_FILE_TYPE",
            message="Text files cannot contain binary data.",
        )
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise AppError(
            status_code=400,
            code="UNSUPPORTED_FILE_TYPE",
            message="Text and Markdown files must be valid UTF-8.",
        ) from exc


def create_document_upload(
    *,
    db: Session,
    current_user: User,
    file: UploadFile,
    visibility: DocumentVisibility,
    title: str | None,
    upload_dir: Path,
    max_upload_bytes: int,
) -> Document:
    """Validate, store, deduplicate, and record an uploaded document."""
    safe_filename = _sanitize_original_filename(file.filename)
    ext, spec = _validate_file_type(file, safe_filename)
    saved = save_upload(
        upload_dir=upload_dir,
        file=file,
        extension=ext,
        max_bytes=max_upload_bytes,
    )

    try:
        if spec.is_text:
            _validate_utf8_text(resolve_upload_path(upload_dir, saved.stored_filename))

        existing = db.scalar(
            select(Document).where(
                Document.owner_id == current_user.id,
                Document.file_hash == saved.file_hash,
            )
        )
        if existing is not None:
            raise AppError(
                status_code=409,
                code="DUPLICATE_DOCUMENT",
                message="You have already uploaded this document.",
                details={"existing_document_id": str(existing.id)},
            )

        document = Document(
            owner_id=current_user.id,
            title=_resolve_title(title, safe_filename),
            original_filename=safe_filename,
            stored_filename=saved.stored_filename,
            file_type=ext,
            file_size=saved.file_size,
            file_hash=saved.file_hash,
            status=DocumentStatus.PROCESSING.value,
            visibility=visibility.value,
        )
        db.add(document)
        db.commit()
        db.refresh(document)
        return document
    except Exception:
        db.rollback()
        delete_stored_file(upload_dir, saved.stored_filename)
        raise


def _can_read(doc: Document, current_user: User) -> bool:
    return (
        current_user.role == UserRole.ADMIN.value
        or doc.owner_id == current_user.id
        or doc.visibility == DocumentVisibility.SHARED.value
    )


def _can_modify(doc: Document, current_user: User) -> bool:
    return current_user.role == UserRole.ADMIN.value or doc.owner_id == current_user.id


def list_documents(
    *,
    db: Session,
    current_user: User,
    limit: int,
    offset: int,
) -> tuple[list[Document], int]:
    """List documents visible to the current user with pagination."""
    stmt = select(Document)
    count_stmt = select(func.count()).select_from(Document)

    if current_user.role != UserRole.ADMIN.value:
        access_filter = or_(
            Document.owner_id == current_user.id,
            Document.visibility == DocumentVisibility.SHARED.value,
        )
        stmt = stmt.where(access_filter)
        count_stmt = count_stmt.where(access_filter)

    total = db.scalar(count_stmt) or 0
    items = list(
        db.scalars(stmt.order_by(Document.created_at.desc()).limit(limit).offset(offset)).all()
    )
    return items, total


def get_document(
    *,
    db: Session,
    document_id: uuid.UUID,
    current_user: User,
) -> Document:
    """Return a single document if the current user is allowed to read it."""
    doc = db.get(Document, document_id)
    if doc is None:
        raise AppError(
            status_code=404,
            code="DOCUMENT_NOT_FOUND",
            message="Document not found.",
        )
    if not _can_read(doc, current_user):
        raise AppError(
            status_code=403,
            code="FORBIDDEN",
            message="You do not have access to this document.",
        )
    return doc


def update_document_visibility(
    *,
    db: Session,
    document_id: uuid.UUID,
    visibility: DocumentVisibility,
    current_user: User,
) -> Document:
    """Update a document's visibility if owned by user or admin."""
    doc = db.get(Document, document_id)
    if doc is None:
        raise AppError(
            status_code=404,
            code="DOCUMENT_NOT_FOUND",
            message="Document not found.",
        )
    if not _can_modify(doc, current_user):
        raise AppError(
            status_code=403,
            code="FORBIDDEN",
            message="Only the document owner or an admin can update this document.",
        )
    doc.visibility = visibility.value
    db.commit()
    db.refresh(doc)
    return doc


def delete_document(
    *,
    db: Session,
    document_id: uuid.UUID,
    current_user: User,
    upload_dir: Path,
) -> None:
    """Delete a document (cascading chunks) and remove its stored file."""
    doc = db.get(Document, document_id)
    if doc is None:
        raise AppError(
            status_code=404,
            code="DOCUMENT_NOT_FOUND",
            message="Document not found.",
        )
    if not _can_modify(doc, current_user):
        raise AppError(
            status_code=403,
            code="FORBIDDEN",
            message="Only the document owner or an admin can delete this document.",
        )
    stored_filename = doc.stored_filename
    db.delete(doc)
    db.commit()
    delete_stored_file(upload_dir, stored_filename)
