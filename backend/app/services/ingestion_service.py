import uuid
from collections.abc import Callable
from pathlib import Path

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.logging import get_logger
from app.llm.embeddings import Embedder, EmbedderError
from app.models.chunk import Chunk
from app.models.document import Document, DocumentStatus
from app.services.chunker_service import chunk_document
from app.services.parser_service import DocumentParseError, parse_document
from app.services.storage_service import resolve_upload_path

logger = get_logger("app.services.ingestion")


def _mark_failed(db: Session, document_id: uuid.UUID, message: str) -> None:
    db.rollback()
    doc = db.get(Document, document_id)
    if doc is None:
        return
    doc.status = DocumentStatus.FAILED.value
    doc.error_message = message[:500]
    db.commit()


def ingest_document(
    *,
    document_id: uuid.UUID,
    upload_dir: Path,
    settings: Settings,
    embedder: Embedder,
    session_factory: Callable[[], Session],
) -> None:
    """Parse, chunk, embed, and persist chunks for an uploaded document."""
    db = session_factory()
    try:
        doc = db.get(Document, document_id)
        if doc is None:
            return

        file_path = resolve_upload_path(upload_dir, doc.stored_filename)
        if not file_path.exists():
            _mark_failed(db, document_id, "Uploaded file could not be found for indexing.")
            return

        parsed = parse_document(file_path, doc.file_type)
        text_chunks = chunk_document(
            parsed,
            chunk_size_tokens=settings.chunk_size_tokens,
            chunk_overlap_tokens=settings.chunk_overlap_tokens,
        )
        if not text_chunks:
            _mark_failed(db, document_id, "Document produced no indexable text chunks.")
            return

        batch_size = max(1, settings.embedding_batch_size)
        vectors: list[list[float]] = []
        for start in range(0, len(text_chunks), batch_size):
            batch_texts = [item.content for item in text_chunks[start : start + batch_size]]
            batch_vectors = embedder.embed_texts(
                batch_texts,
                timeout_s=settings.embedding_timeout_seconds,
            )
            vectors.extend(batch_vectors)

        if len(vectors) != len(text_chunks):
            _mark_failed(db, document_id, "Embedding count mismatch during indexing.")
            return

        # Re-check in case the document was deleted while embeddings were running.
        doc = db.get(Document, document_id)
        if doc is None:
            return

        db.execute(delete(Chunk).where(Chunk.document_id == doc.id))
        for item, vector in zip(text_chunks, vectors, strict=True):
            db.add(
                Chunk(
                    document_id=doc.id,
                    chunk_index=item.chunk_index,
                    content=item.content,
                    page_number=item.page_number,
                    char_start=item.char_start,
                    char_end=item.char_end,
                    embedding=vector,
                    embedding_model=embedder.model_name,
                    token_estimate=item.token_estimate,
                )
            )

        doc.page_count = parsed.page_count
        doc.status = DocumentStatus.READY.value
        doc.error_message = None
        db.commit()
        logger.info("ingestion_complete document_id=%s chunk_count=%s", doc.id, len(text_chunks))
    except (DocumentParseError, EmbedderError) as exc:
        logger.warning(
            "ingestion_failed document_id=%s reason=%s",
            document_id,
            type(exc).__name__,
        )
        _mark_failed(db, document_id, str(exc))
    except Exception as exc:
        logger.exception(
            "ingestion_unexpected_error document_id=%s error=%s",
            document_id,
            type(exc).__name__,
        )
        _mark_failed(db, document_id, "Document indexing failed due to an internal error.")
    finally:
        db.close()
