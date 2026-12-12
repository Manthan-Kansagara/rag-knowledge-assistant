from typing import Protocol, TypeVar

ChunkT = TypeVar("ChunkT")


class Reranker(Protocol):
    """Phase 2 extension point for cross-encoder reranking of retrieved chunks."""

    def rerank(self, *, query: str, chunks: list[ChunkT], top_k: int) -> list[ChunkT]: ...


class NoOpReranker:
    """Default Phase 1 pass-through reranker that preserves retrieval order."""

    def rerank(self, *, query: str, chunks: list[ChunkT], top_k: int) -> list[ChunkT]:
        _ = query
        return chunks[:top_k]
