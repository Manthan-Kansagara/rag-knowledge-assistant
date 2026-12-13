import time

from pydantic import BaseModel

from app.core.observability import TracingRecorder
from app.llm.base import LLMClient, LLMResult, LLMUnavailableError, Message
from app.llm.embeddings import Embedder, EmbedderError


class TracedLLMClient:
    """LLMClient wrapper emitting sanitized latency and token telemetry."""

    def __init__(
        self,
        inner: LLMClient,
        *,
        tracer: TracingRecorder,
        fallback_model_name: str = "unknown",
    ) -> None:
        self._inner = inner
        self._tracer = tracer
        self._fallback_model_name = fallback_model_name

    def generate(
        self,
        *,
        system: str,
        messages: list[Message],
        response_schema: type[BaseModel] | None = None,
        timeout_s: float = 30,
    ) -> LLMResult:
        start = time.perf_counter()
        schema_name = response_schema.__name__ if response_schema is not None else "text"
        try:
            result = self._inner.generate(
                system=system,
                messages=messages,
                response_schema=response_schema,
                timeout_s=timeout_s,
            )
        except LLMUnavailableError:
            elapsed_ms = (time.perf_counter() - start) * 1000
            self._tracer.record_generation(
                name=f"llm:{schema_name}",
                model=self._fallback_model_name,
                input_tokens=None,
                output_tokens=None,
                latency_ms=elapsed_ms,
                success=False,
                metadata={"schema": schema_name},
            )
            raise

        self._tracer.record_generation(
            name=f"llm:{schema_name}",
            model=result.model,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            latency_ms=result.latency_ms,
            success=True,
            metadata={"schema": schema_name},
        )
        return result


class TracedEmbedder:
    """Embedder wrapper emitting sanitized batch count and latency telemetry."""

    def __init__(self, inner: Embedder, *, tracer: TracingRecorder) -> None:
        self._inner = inner
        self._tracer = tracer

    @property
    def model_name(self) -> str:
        return self._inner.model_name

    @property
    def dimension(self) -> int:
        return self._inner.dimension

    def embed_texts(self, texts: list[str], *, timeout_s: float = 30.0) -> list[list[float]]:
        start = time.perf_counter()
        try:
            vectors = self._inner.embed_texts(texts, timeout_s=timeout_s)
        except EmbedderError:
            self._tracer.record_embedding(
                model=self._inner.model_name,
                batch_size=len(texts),
                latency_ms=(time.perf_counter() - start) * 1000,
                success=False,
            )
            raise

        self._tracer.record_embedding(
            model=self._inner.model_name,
            batch_size=len(texts),
            latency_ms=(time.perf_counter() - start) * 1000,
            success=True,
        )
        return vectors
