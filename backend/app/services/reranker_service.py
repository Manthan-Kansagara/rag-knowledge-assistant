from dataclasses import replace
from pathlib import Path
from typing import Any, Protocol, TypeVar

from app.core.config import Settings
from app.core.logging import get_logger

logger = get_logger("app.reranker")
ChunkT = TypeVar("ChunkT")


class Reranker(Protocol):
    """Cross-encoder reranking interface over retrieved candidate chunks."""

    def rerank(self, *, query: str, chunks: list[ChunkT], top_k: int) -> list[ChunkT]: ...


class NoOpReranker:
    """Default pass-through reranker preserving original retrieval order."""

    def rerank(self, *, query: str, chunks: list[ChunkT], top_k: int) -> list[ChunkT]:
        _ = query
        return chunks[:top_k]


class FlashRankReranker:
    """Lightweight ONNX cross-encoder reranker backed by FlashRank (no PyTorch required)."""

    def __init__(
        self,
        *,
        model_name: str = "ms-marco-TinyBERT-L-2-v2",
        cache_dir: str = "./.cache/flashrank",
        ranker: Any | None = None,
    ) -> None:
        self._model_name = model_name
        self._cache_dir = cache_dir
        self._ranker = ranker

    def _get_ranker(self) -> Any:
        if self._ranker is None:
            from flashrank import Ranker  # type: ignore[import-untyped]

            Path(self._cache_dir).mkdir(parents=True, exist_ok=True)
            self._ranker = Ranker(model_name=self._model_name, cache_dir=self._cache_dir)
        return self._ranker

    def rerank(self, *, query: str, chunks: list[ChunkT], top_k: int) -> list[ChunkT]:
        if not chunks or top_k <= 0:
            return []
        if len(chunks) == 1:
            return chunks[:top_k]

        passages: list[dict[str, Any]] = []
        for idx, chunk in enumerate(chunks):
            content = getattr(chunk, "content", None)
            if not isinstance(content, str):
                return chunks[:top_k]
            passages.append({"id": idx, "text": content})

        try:
            from flashrank import RerankRequest

            ranker = self._get_ranker()
            results = ranker.rerank(RerankRequest(query=query, passages=passages))
        except Exception as exc:
            logger.warning("flashrank_rerank_fallback err=%s", type(exc).__name__)
            return chunks[:top_k]

        reranked: list[ChunkT] = []
        seen_ids: set[int] = set()
        for entry in results:
            if not isinstance(entry, dict):
                continue
            raw_id = entry.get("id")
            if isinstance(raw_id, bool) or not isinstance(raw_id, int):
                continue
            if raw_id in seen_ids or not (0 <= raw_id < len(chunks)):
                continue
            seen_ids.add(raw_id)
            item = chunks[raw_id]
            raw_score = entry.get("score")
            score_val: float | None = None
            if raw_score is not None:
                try:
                    score_val = float(raw_score)
                except (TypeError, ValueError):
                    score_val = None
            if score_val is not None and hasattr(item, "score"):
                item = replace(
                    item,
                    score=score_val,
                    rank=len(reranked) + 1,
                )  # type: ignore[type-var]
            reranked.append(item)
            if len(reranked) >= top_k:
                break

        return reranked if reranked else chunks[:top_k]


def build_reranker(settings: Settings) -> Reranker:
    """Return FlashRankReranker when enabled, otherwise NoOpReranker."""
    if not settings.reranker_enabled:
        return NoOpReranker()
    return FlashRankReranker(
        model_name=settings.reranker_model,
        cache_dir=settings.reranker_cache_dir,
    )
