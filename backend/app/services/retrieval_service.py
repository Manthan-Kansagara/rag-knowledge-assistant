import uuid
from dataclasses import dataclass, replace

from sqlalchemy import ColumnElement, and_, func, or_, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.llm.embeddings import Embedder
from app.models.chunk import Chunk
from app.models.document import Document, DocumentStatus, DocumentVisibility
from app.models.user import User, UserRole
from app.services.reranker_service import NoOpReranker, Reranker

RRF_K = 60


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
    vector_score: float | None = None
    keyword_score: float | None = None


@dataclass(frozen=True)
class RetrievalOutcome:
    relevant_chunks: list[RetrievedChunk]
    closest_chunks: list[RetrievedChunk]


def build_document_access_filter(
    current_user: User,
    *,
    shared_only: bool = False,
) -> ColumnElement[bool]:
    """Build SQL filter restricting retrieval to ready documents the user may read."""
    ready_filter = Document.status == DocumentStatus.READY.value
    if shared_only:
        return and_(ready_filter, Document.visibility == DocumentVisibility.SHARED.value)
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
    shared_only: bool = False,
) -> list[RetrievedChunk]:
    """Retrieve top-k chunks by cosine similarity with SQL-level access filtering."""
    if top_k <= 0:
        return []

    distance_expr = Chunk.embedding.cosine_distance(query_embedding)
    stmt = (
        select(Chunk, Document.title, distance_expr.label("distance"))
        .join(Document, Chunk.document_id == Document.id)
        .where(build_document_access_filter(current_user, shared_only=shared_only))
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
                vector_score=similarity,
            )
        )
    return results


def retrieve_keyword_chunks(
    db: Session,
    *,
    query: str,
    current_user: User,
    top_n: int,
    shared_only: bool = False,
) -> list[RetrievedChunk]:
    """Retrieve top-N chunks via PostgreSQL full-text search with SQL-level access filtering."""
    cleaned_query = query.strip()
    if not cleaned_query or top_n <= 0:
        return []

    ts_query = func.plainto_tsquery("english", cleaned_query)
    rank_expr = func.ts_rank_cd(Chunk.tsv, ts_query)
    stmt = (
        select(Chunk, Document.title, rank_expr.label("kw_score"))
        .join(Document, Chunk.document_id == Document.id)
        .where(
            build_document_access_filter(current_user, shared_only=shared_only),
            Chunk.tsv.op("@@")(ts_query),
        )
        .order_by(rank_expr.desc())
        .limit(top_n)
    )

    rows = db.execute(stmt).all()
    results: list[RetrievedChunk] = []
    for chunk, doc_title, kw_score in rows:
        score_val = float(kw_score)
        results.append(
            RetrievedChunk(
                chunk_id=chunk.id,
                document_id=chunk.document_id,
                document_title=doc_title,
                page_number=chunk.page_number,
                chunk_index=chunk.chunk_index,
                content=chunk.content,
                score=score_val,
                rank=len(results) + 1,
                keyword_score=score_val,
            )
        )
    return results


def fuse_rrf(
    vector_chunks: list[RetrievedChunk],
    keyword_chunks: list[RetrievedChunk],
    *,
    top_k: int,
    rrf_k: int = RRF_K,
) -> list[RetrievedChunk]:
    """Merge ranked vector and keyword results using Reciprocal Rank Fusion."""
    if top_k <= 0:
        return []

    rrf_scores: dict[uuid.UUID, float] = {}
    by_id: dict[uuid.UUID, RetrievedChunk] = {}
    vec_scores: dict[uuid.UUID, float] = {}
    kw_scores: dict[uuid.UUID, float] = {}

    for item in vector_chunks:
        rrf_scores[item.chunk_id] = rrf_scores.get(item.chunk_id, 0.0) + 1.0 / (rrf_k + item.rank)
        by_id[item.chunk_id] = item
        if item.vector_score is not None:
            vec_scores[item.chunk_id] = item.vector_score

    for item in keyword_chunks:
        rrf_scores[item.chunk_id] = rrf_scores.get(item.chunk_id, 0.0) + 1.0 / (rrf_k + item.rank)
        by_id.setdefault(item.chunk_id, item)
        if item.keyword_score is not None:
            kw_scores[item.chunk_id] = item.keyword_score

    ordered_ids = sorted(
        by_id.keys(),
        key=lambda cid: (
            -rrf_scores[cid],
            -(vec_scores.get(cid, -1.0)),
            by_id[cid].chunk_index,
            str(cid),
        ),
    )[:top_k]

    return [
        replace(
            by_id[cid],
            score=rrf_scores[cid],
            rank=idx,
            vector_score=vec_scores.get(cid),
            keyword_score=kw_scores.get(cid),
        )
        for idx, cid in enumerate(ordered_ids, start=1)
    ]


def _passes_relevance(chunk: RetrievedChunk, *, threshold: float, mode: str) -> bool:
    if mode == "hybrid":
        vec_ok = chunk.vector_score is not None and chunk.vector_score >= threshold
        kw_ok = chunk.keyword_score is not None and chunk.keyword_score > 0.0
        return vec_ok or kw_ok
    return chunk.score >= threshold


def retrieve_chunks_with_candidates(
    db: Session,
    *,
    query: str,
    current_user: User,
    embedder: Embedder,
    settings: Settings,
    reranker: Reranker | None = None,
    min_relevance: float | None = None,
    shared_only: bool = False,
    top_k_override: int | None = None,
) -> RetrievalOutcome:
    """Retrieve accessible chunks (vector or hybrid RRF) plus closest candidates."""
    cleaned_query = query.strip()
    if not cleaned_query:
        return RetrievalOutcome(relevant_chunks=[], closest_chunks=[])

    vectors = embedder.embed_texts(
        [cleaned_query],
        timeout_s=settings.embedding_timeout_seconds,
    )
    if not vectors:
        return RetrievalOutcome(relevant_chunks=[], closest_chunks=[])

    final_top_k = top_k_override if top_k_override is not None else settings.top_k
    active_reranker = reranker if reranker is not None else NoOpReranker()
    is_reranking = not isinstance(active_reranker, NoOpReranker)
    candidate_pool = max(settings.top_n, final_top_k)
    pre_rerank_limit = candidate_pool if is_reranking else final_top_k

    mode = settings.retrieval_mode.lower()
    if mode == "hybrid":
        vector_hits = retrieve_vector_chunks(
            db,
            query_embedding=vectors[0],
            current_user=current_user,
            top_k=candidate_pool,
            min_relevance=None,
            shared_only=shared_only,
        )
        keyword_hits = retrieve_keyword_chunks(
            db,
            query=cleaned_query,
            current_user=current_user,
            top_n=candidate_pool,
            shared_only=shared_only,
        )
        all_candidates = fuse_rrf(vector_hits, keyword_hits, top_k=pre_rerank_limit)
    else:
        all_candidates = retrieve_vector_chunks(
            db,
            query_embedding=vectors[0],
            current_user=current_user,
            top_k=pre_rerank_limit,
            min_relevance=None,
            shared_only=shared_only,
        )

    ranked_candidates = active_reranker.rerank(
        query=cleaned_query,
        chunks=all_candidates,
        top_k=final_top_k,
    )
    threshold = settings.min_relevance if min_relevance is None else min_relevance
    relevant = [
        chunk
        for chunk in ranked_candidates
        if _passes_relevance(chunk, threshold=threshold, mode=mode)
    ]
    return RetrievalOutcome(relevant_chunks=relevant, closest_chunks=ranked_candidates)


def retrieve_chunks(
    db: Session,
    *,
    query: str,
    current_user: User,
    embedder: Embedder,
    settings: Settings,
    reranker: Reranker | None = None,
    min_relevance: float | None = None,
    shared_only: bool = False,
) -> list[RetrievedChunk]:
    """Embed a user query and retrieve accessible top-k chunks passing relevance."""
    return retrieve_chunks_with_candidates(
        db,
        query=query,
        current_user=current_user,
        embedder=embedder,
        settings=settings,
        reranker=reranker,
        min_relevance=min_relevance,
        shared_only=shared_only,
    ).relevant_chunks
