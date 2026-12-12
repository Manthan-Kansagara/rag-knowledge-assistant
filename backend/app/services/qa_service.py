import time
from functools import lru_cache
from pathlib import Path

from app.core.config import Settings
from app.llm.base import LLMClient, Message
from app.schemas.qa import AnswerResult, CitationItem, LLMAnswerPayload
from app.services.retrieval_service import RetrievedChunk

_PROMPT_PATH = Path(__file__).resolve().parent.parent / "llm" / "prompts" / "rag_answer.md"
ABSTAIN_MESSAGE = "I could not find an answer to that question in the accessible documents."
_SNIPPET_MAX_CHARS = 240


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
        chunk = chunks[idx - 1]
        citations.append(
            CitationItem(
                index=idx,
                chunk_id=chunk.chunk_id,
                document_id=chunk.document_id,
                document_title=chunk.document_title,
                page_number=chunk.page_number,
                snippet=_make_snippet(chunk.content),
                score=round(chunk.score, 4),
            )
        )
    return citations


def generate_grounded_answer(
    *,
    question: str,
    chunks: list[RetrievedChunk],
    llm_client: LLMClient,
    settings: Settings,
    history: list[Message] | None = None,
) -> AnswerResult:
    """Generate a cited answer strictly from retrieved chunks using structured LLM output."""
    start = time.perf_counter()
    if not chunks:
        return AnswerResult(
            answer=ABSTAIN_MESSAGE,
            citations=[],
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
            can_answer=False,
            abstained=True,
            latency_ms=latency_ms,
        )

    citations = _build_verified_citations(payload.used_sources, chunks)
    return AnswerResult(
        answer=payload.answer.strip(),
        citations=citations,
        can_answer=True,
        abstained=False,
        latency_ms=latency_ms,
    )
