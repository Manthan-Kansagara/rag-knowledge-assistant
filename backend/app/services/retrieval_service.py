import uuid
from dataclasses import dataclass

from sqlalchemy import ColumnElement, and_, or_, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.llm.embeddings import Embedder
from app.models.chunk import Chunk
from app.models.document import Document, DocumentStatus, DocumentVisibility
from app.models.user import User, UserRole
from app.services.reranker_service import NoOpReranker, Reranker


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_title: str
    page_number: int | None
    chunk_index: int
    content: str
    score: float
    rank: int


def build_document_access_filter(current_user: User) -> ColumnElement[bool]:
    """Build SQL filter restricting retrieval to ready documents the user may read."""
    ready_filter = Document.status == DocumentStatus.READY.value
    if current_user.role == UserRole.ADMIN.value:
        return ready_filter
    visibility_filter = or_(
        Document.owner_id == current_user.id,
        Document.visibility == DocumentVisibility.SHARED.value,
    )
    return and_(ready_filter, visibility_filter)


def retrieve_vector_chunks(
    db: Session,
    *,
    query_embedding: list[float],
    current_user: User,
    top_k: int,
    min_relevance: float | None = None,
) -> list[RetrievedChunk]:
    """Retrieve top-k chunks by cosine similarity with SQL-level access filtering."""
    if top_k <= 0:
        return []

    distance_expr = Chunk.embedding.cosine_distance(query_embedding)
    stmt = (
        select(Chunk, Document.title, distance_expr.label("distance"))
        .join(Document, Chunk.document_id == Document.id)
        .where(build_document_access_filter(current_user))
        .order_by(distance_expr.asc())
        .limit(top_k)
    )

    rows = db.execute(stmt).all()
    results: list[RetrievedChunk] = []
    for chunk, doc_title, distance in rows:
        similarity = 1.0 - float(distance)
        if min_relevance is not None and similarity < min_relevance:
            continue
        results.append(
            RetrievedChunk(
                chunk_id=chunk.id,
                document_id=chunk.document_id,
                document_title=doc_title,
                page_number=chunk.page_number,
                chunk_index=chunk.chunk_index,
                content=chunk.content,
                score=similarity,
                rank=len(results) + 1,
            )
        )
    return results


def retrieve_chunks(
    db: Session,
    *,
    query: str,
    current_user: User,
    embedder: Embedder,
    settings: Settings,
    reranker: Reranker | None = None,
    min_relevance: float | None = None,
) -> list[RetrievedChunk]:
    """Embed a user query and retrieve accessible top-k chunks."""
    cleaned_query = query.strip()
    if not cleaned_query:
        return []

    vectors = embedder.embed_texts(
        [cleaned_query],
        timeout_s=settings.embedding_timeout_seconds,
    )
    if not vectors:
        return []

    threshold = settings.min_relevance if min_relevance is None else min_relevance
    candidates = retrieve_vector_chunks(
        db,
        query_embedding=vectors[0],
        current_user=current_user,
        top_k=settings.top_k,
        min_relevance=threshold,
    )
    active_reranker = reranker if reranker is not None else NoOpReranker()
    return active_reranker.rerank(
        query=cleaned_query,
        chunks=candidates,
        top_k=settings.top_k,
    )
