import uuid

from pydantic import BaseModel, Field


class LLMAnswerPayload(BaseModel):
    """Structured JSON returned by the LLM for grounded RAG responses."""

    answer: str = Field(min_length=1, max_length=10000)
    used_sources: list[int] = Field(default_factory=list)
    can_answer: bool


class CitationItem(BaseModel):
    """Server-verified citation built exclusively from stored chunk metadata."""

    index: int
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_title: str
    page_number: int | None
    snippet: str
    score: float


class AnswerResult(BaseModel):
    """Final grounded answer payload produced by qa_service."""

    answer: str
    citations: list[CitationItem]
    closest_sources: list[CitationItem] = Field(default_factory=list)
    can_answer: bool
    abstained: bool
    latency_ms: int
