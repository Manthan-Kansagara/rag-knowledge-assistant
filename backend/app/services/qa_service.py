import time
from functools import lru_cache
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError
from app.llm.base import LLMClient, LLMUnavailableError, Message
from app.llm.embeddings import Embedder, EmbedderError
from app.models.user import User
from app.schemas.qa import (
    AnswerResult,
    CitationItem,
    KnowledgeSearchResponse,
    LLMAnswerPayload,
)
from app.services.reranker_service import Reranker
from app.services.retrieval_service import (
    RetrievedChunk,
    retrieve_chunks_with_candidates,
)

_PROMPT_PATH = Path(__file__).resolve().parent.parent / "llm" / "prompts" / "rag_answer.md"
ABSTAIN_MESSAGE = "I could not find an answer to that question in the accessible documents."
_SNIPPET_MAX_CHARS = 240
_MAX_CLOSEST_SOURCES = 3


@lru_cache
def load_rag_system_prompt() -> str:
    """Load the versioned RAG answer system prompt from disk."""
    return _PROMPT_PATH.read_text(encoding="utf-8").strip()


def _format_context(chunks: list[RetrievedChunk]) -> str:
    blocks: list[str] = []
    for idx, chunk in enumerate(chunks, start=1):
        page_label = f"Page {chunk.page_number}" if chunk.page_number is not None else "No page"
        blocks.append(f"[{idx}] (Document: {chunk.document_title} | {page_label})\n{chunk.content}")
    return "\n\n".join(blocks)


def _make_snippet(content: str) -> str:
    compact = " ".join(content.split())
    if len(compact) <= _SNIPPET_MAX_CHARS:
        return compact
    return compact[: _SNIPPET_MAX_CHARS - 3].rstrip() + "..."


def _chunk_to_citation(index: int, chunk: RetrievedChunk) -> CitationItem:
    return CitationItem(
        index=index,
        chunk_id=chunk.chunk_id,
        document_id=chunk.document_id,
        document_title=chunk.document_title,
        page_number=chunk.page_number,
        snippet=_make_snippet(chunk.content),
        score=round(chunk.score, 4),
    )


def _build_verified_citations(
    used_sources: list[int],
    chunks: list[RetrievedChunk],
) -> list[CitationItem]:
    citations: list[CitationItem] = []
    seen: set[int] = set()
    for idx in used_sources:
        if idx in seen or idx < 1 or idx > len(chunks):
            continue
        seen.add(idx)
        citations.append(_chunk_to_citation(idx, chunks[idx - 1]))
    return citations


def _build_closest_citations(chunks: list[RetrievedChunk]) -> list[CitationItem]:
    return [
        _chunk_to_citation(idx, chunk)
        for idx, chunk in enumerate(chunks[:_MAX_CLOSEST_SOURCES], start=1)
    ]


def generate_grounded_answer(
    *,
    question: str,
    chunks: list[RetrievedChunk],
    llm_client: LLMClient,
    settings: Settings,
    history: list[Message] | None = None,
    closest_chunks: list[RetrievedChunk] | None = None,
) -> AnswerResult:
    """Generate a cited answer strictly from retrieved chunks using structured LLM output."""
    start = time.perf_counter()
    fallback_candidates = closest_chunks if closest_chunks is not None else chunks

    if not chunks:
        return AnswerResult(
            answer=ABSTAIN_MESSAGE,
            citations=[],
            closest_sources=_build_closest_citations(fallback_candidates),
            can_answer=False,
            abstained=True,
            latency_ms=round((time.perf_counter() - start) * 1000),
        )

    context_text = _format_context(chunks)
    prompt_user_content = (
        f"<context>\n{context_text}\n</context>\n\n<question>\n{question.strip()}\n</question>"
    )

    messages: list[Message] = list(history or [])
    messages.append(Message(role="user", content=prompt_user_content))

    result = llm_client.generate(
        system=load_rag_system_prompt(),
        messages=messages,
        response_schema=LLMAnswerPayload,
        timeout_s=settings.llm_timeout_seconds,
    )
    if not isinstance(result.parsed, LLMAnswerPayload):
        raise TypeError("Expected parsed LLMAnswerPayload from LLMClient.")

    payload = result.parsed
    latency_ms = round((time.perf_counter() - start) * 1000)

    if not payload.can_answer:
        return AnswerResult(
            answer=payload.answer.strip() or ABSTAIN_MESSAGE,
            citations=[],
            closest_sources=_build_closest_citations(fallback_candidates),
            can_answer=False,
            abstained=True,
            latency_ms=latency_ms,
        )

    citations = _build_verified_citations(payload.used_sources, chunks)
    if not citations:
        # Never return an ungrounded claim without at least one verified source citation.
        return AnswerResult(
            answer=ABSTAIN_MESSAGE,
            citations=[],
            closest_sources=_build_closest_citations(fallback_candidates),
            can_answer=False,
            abstained=True,
            latency_ms=latency_ms,
        )

    return AnswerResult(
        answer=payload.answer.strip(),
        citations=citations,
        closest_sources=[],
        can_answer=True,
        abstained=False,
        latency_ms=latency_ms,
    )


def answer_question(
    *,
    db: Session,
    question: str,
    current_user: User,
    embedder: Embedder,
    llm_client: LLMClient,
    settings: Settings,
    retrieval_query: str | None = None,
    history: list[Message] | None = None,
    reranker: Reranker | None = None,
) -> AnswerResult:
    """Retrieve accessible chunks and generate a grounded answer or abstain safely."""
    try:
        outcome = retrieve_chunks_with_candidates(
            db,
            query=retrieval_query if retrieval_query is not None else question,
            current_user=current_user,
            embedder=embedder,
            settings=settings,
            reranker=reranker,
        )
    except EmbedderError as exc:
        raise AppError(
            status_code=503,
            code="AI_UNAVAILABLE",
            message="The AI retrieval service is temporarily unavailable.",
        ) from exc

    try:
        return generate_grounded_answer(
            question=question,
            chunks=outcome.relevant_chunks,
            closest_chunks=outcome.closest_chunks,
            llm_client=llm_client,
            settings=settings,
            history=history,
        )
    except LLMUnavailableError as exc:
        raise AppError(
            status_code=503,
            code="AI_UNAVAILABLE",
            message="The AI answer service is temporarily unavailable.",
        ) from exc


def search_shared_knowledge(
    *,
    db: Session,
    query: str,
    current_user: User,
    embedder: Embedder,
    llm_client: LLMClient,
    settings: Settings,
    top_k: int = 5,
    include_answer: bool = True,
    reranker: Reranker | None = None,
) -> KnowledgeSearchResponse:
    """Statelessly retrieve shared-KB passages and optionally synthesize a short grounded answer."""
    start = time.perf_counter()
    try:
        outcome = retrieve_chunks_with_candidates(
            db,
            query=query,
            current_user=current_user,
            embedder=embedder,
            settings=settings,
            reranker=reranker,
            shared_only=True,
            top_k_override=top_k,
        )
    except EmbedderError as exc:
        raise AppError(
            status_code=503,
            code="AI_UNAVAILABLE",
            message="The AI retrieval service is temporarily unavailable.",
        ) from exc

    if not include_answer:
        elapsed_ms = round((time.perf_counter() - start) * 1000)
        if not outcome.relevant_chunks:
            return KnowledgeSearchResponse(
                query=query,
                abstained=True,
                answer=None,
                citations=[],
                latency_ms=elapsed_ms,
            )
        citations = [
            _chunk_to_citation(idx, chunk)
            for idx, chunk in enumerate(outcome.relevant_chunks, start=1)
        ]
        return KnowledgeSearchResponse(
            query=query,
            abstained=False,
            answer=None,
            citations=citations,
            latency_ms=elapsed_ms,
        )

    try:
        result = generate_grounded_answer(
            question=query,
            chunks=outcome.relevant_chunks,
            closest_chunks=outcome.closest_chunks,
            llm_client=llm_client,
            settings=settings,
        )
    except LLMUnavailableError as exc:
        raise AppError(
            status_code=503,
            code="AI_UNAVAILABLE",
            message="The AI answer service is temporarily unavailable.",
        ) from exc

    return KnowledgeSearchResponse(
        query=query,
        abstained=result.abstained,
        answer=result.answer,
        citations=result.citations if not result.abstained else result.closest_sources,
        latency_ms=result.latency_ms,
    )
