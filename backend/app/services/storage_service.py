import hashlib
import uuid
from dataclasses import dataclass
from pathlib import Path

from fastapi import UploadFile

from app.core.errors import AppError

_STREAM_CHUNK_SIZE = 65536


@dataclass(frozen=True)
class SavedFile:
    stored_filename: str
    file_size: int
    file_hash: str


def resolve_upload_path(upload_dir: Path, filename: str) -> Path:
    """Resolve a server-generated filename safely within upload_dir."""
    base_dir = upload_dir.resolve()
    target = (base_dir / filename).resolve()
    if target.parent != base_dir:
        raise AppError(
            status_code=400,
            code="INVALID_FILENAME",
            message="Invalid storage path.",
        )
    return target


def save_upload(
    *,
    upload_dir: Path,
    file: UploadFile,
    extension: str,
    max_bytes: int,
) -> SavedFile:
    """Stream an uploaded file to a random UUID filename while hashing and enforcing max size."""
    upload_dir.mkdir(parents=True, exist_ok=True)
    stored_filename = f"{uuid.uuid4().hex}.{extension}"
    target = resolve_upload_path(upload_dir, stored_filename)

    hasher = hashlib.sha256()
    total_bytes = 0

    try:
        with target.open("wb") as out:
            while chunk := file.file.read(_STREAM_CHUNK_SIZE):
                total_bytes += len(chunk)
                if total_bytes > max_bytes:
                    raise AppError(
                        status_code=413,
                        code="FILE_TOO_LARGE",
                        message=f"File exceeds maximum allowed size of {max_bytes} bytes.",
                    )
                hasher.update(chunk)
                out.write(chunk)
    except Exception:
        target.unlink(missing_ok=True)
        raise

    if total_bytes == 0:
        target.unlink(missing_ok=True)
        raise AppError(
            status_code=400,
            code="EMPTY_FILE",
            message="Uploaded file is empty.",
        )

    return SavedFile(
        stored_filename=stored_filename,
        file_size=total_bytes,
        file_hash=hasher.hexdigest(),
    )


def delete_stored_file(upload_dir: Path, stored_filename: str) -> None:
    """Remove a stored document file if it exists."""
    target = resolve_upload_path(upload_dir, stored_filename)
    target.unlink(missing_ok=True)
