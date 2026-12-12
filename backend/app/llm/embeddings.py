import time
from collections.abc import Callable
from typing import Any, Protocol

import httpx

from app.core.logging import get_logger

logger = get_logger("app.llm.embeddings")


class EmbedderError(Exception):
    """Safe, user-facing embedding failure without exposing keys or raw stack traces."""


class Embedder(Protocol):
    """Protocol implemented by every text embedding provider."""

    @property
    def model_name(self) -> str: ...

    @property
    def dimension(self) -> int: ...

    def embed_texts(self, texts: list[str], *, timeout_s: float = 30.0) -> list[list[float]]: ...


class OpenAIEmbedder:
    """OpenAI-compatible HTTP embeddings client with bounded retries and logging."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        dimension: int,
        max_retries: int = 2,
        http_client: httpx.Client | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._model = model
        self._dimension = dimension
        self._max_retries = max_retries
        self._http_client = http_client
        self._sleep = sleep_fn

    @property
    def model_name(self) -> str:
        return self._model

    @property
    def dimension(self) -> int:
        return self._dimension

    def embed_texts(self, texts: list[str], *, timeout_s: float = 30.0) -> list[list[float]]:
        if not texts:
            return []
        if not self._api_key.strip():
            raise EmbedderError("Embedding API key is not configured.")

        url = f"{self._base_url}/embeddings"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        payload = {"model": self._model, "input": texts}

        start = time.perf_counter()
        last_error: str = "Embedding request failed."

        for attempt in range(self._max_retries + 1):
            try:
                response = self._post(
                    url=url, headers=headers, payload=payload, timeout_s=timeout_s
                )
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = f"Embedding provider network error ({type(exc).__name__})."
                if attempt < self._max_retries:
                    self._sleep(0.5 * (2**attempt))
                    continue
                self._log_call(
                    batch_size=len(texts),
                    total_tokens=None,
                    latency_ms=self._elapsed_ms(start),
                    success=False,
                )
                raise EmbedderError("Embedding provider timed out or was unreachable.") from exc

            if response.status_code == 429 or response.status_code >= 500:
                last_error = f"Embedding provider returned status {response.status_code}."
                if attempt < self._max_retries:
                    self._sleep(0.5 * (2**attempt))
                    continue
                self._log_call(
                    batch_size=len(texts),
                    total_tokens=None,
                    latency_ms=self._elapsed_ms(start),
                    success=False,
                )
                raise EmbedderError("Embedding provider is temporarily unavailable.")

            if response.status_code >= 400:
                self._log_call(
                    batch_size=len(texts),
                    total_tokens=None,
                    latency_ms=self._elapsed_ms(start),
                    success=False,
                )
                raise EmbedderError(
                    f"Embedding request was rejected (status {response.status_code})."
                )

            return self._parse_response(response.json(), expected_count=len(texts), start=start)

        raise EmbedderError(last_error)

    def _post(
        self,
        *,
        url: str,
        headers: dict[str, str],
        payload: dict[str, Any],
        timeout_s: float,
    ) -> httpx.Response:
        if self._http_client is not None:
            return self._http_client.post(url, headers=headers, json=payload, timeout=timeout_s)
        with httpx.Client(timeout=timeout_s) as client:
            return client.post(url, headers=headers, json=payload)

    def _parse_response(
        self,
        body: Any,
        *,
        expected_count: int,
        start: float,
    ) -> list[list[float]]:
        if not isinstance(body, dict) or not isinstance(body.get("data"), list):
            self._log_call(
                batch_size=expected_count,
                total_tokens=None,
                latency_ms=self._elapsed_ms(start),
                success=False,
            )
            raise EmbedderError("Embedding provider returned an unexpected response format.")

        items = sorted(body["data"], key=lambda item: int(item.get("index", 0)))
        vectors: list[list[float]] = []
        for item in items:
            raw_vec = item.get("embedding") if isinstance(item, dict) else None
            if not isinstance(raw_vec, list) or len(raw_vec) != self._dimension:
                self._log_call(
                    batch_size=expected_count,
                    total_tokens=None,
                    latency_ms=self._elapsed_ms(start),
                    success=False,
                )
                raise EmbedderError(
                    f"Embedding vector length does not match dimension {self._dimension}."
                )
            vectors.append([float(x) for x in raw_vec])

        if len(vectors) != expected_count:
            self._log_call(
                batch_size=expected_count,
                total_tokens=None,
                latency_ms=self._elapsed_ms(start),
                success=False,
            )
            raise EmbedderError("Embedding provider returned an unexpected number of vectors.")

        usage = body.get("usage")
        total_tokens = usage.get("total_tokens") if isinstance(usage, dict) else None
        self._log_call(
            batch_size=expected_count,
            total_tokens=total_tokens if isinstance(total_tokens, int) else None,
            latency_ms=self._elapsed_ms(start),
            success=True,
        )
        return vectors

    def _elapsed_ms(self, start: float) -> int:
        return round((time.perf_counter() - start) * 1000)

    def _log_call(
        self,
        *,
        batch_size: int,
        total_tokens: int | None,
        latency_ms: int,
        success: bool,
    ) -> None:
        logger.info(
            "embedding_call model=%s batch_size=%s total_tokens=%s latency_ms=%s success=%s",
            self._model,
            batch_size,
            total_tokens if total_tokens is not None else "-",
            latency_ms,
            success,
        )
