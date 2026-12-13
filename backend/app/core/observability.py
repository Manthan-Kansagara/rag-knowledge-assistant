from typing import Any, Protocol

from langfuse import Langfuse

from app.core.config import Settings
from app.core.logging import get_logger

logger = get_logger("app.observability")


class TracingRecorder(Protocol):
    """Protocol for recording sanitized LLM and embedding telemetry."""

    def record_generation(
        self,
        *,
        name: str,
        model: str,
        input_tokens: int | None,
        output_tokens: int | None,
        latency_ms: float,
        success: bool,
        metadata: dict[str, Any] | None = None,
    ) -> None: ...

    def record_embedding(
        self,
        *,
        model: str,
        batch_size: int,
        latency_ms: float,
        success: bool,
    ) -> None: ...


class LangfuseRecorder:
    """Optional Langfuse v5 tracer that never logs secrets or raw document contents."""

    def __init__(self, *, client: Any | None = None) -> None:
        self._client = client

    @property
    def enabled(self) -> bool:
        return self._client is not None

    @classmethod
    def from_settings(cls, settings: Settings) -> "LangfuseRecorder":
        if (
            not settings.langfuse_enabled
            or not settings.langfuse_public_key.strip()
            or not settings.langfuse_secret_key.strip()
        ):
            return cls(client=None)

        client = Langfuse(
            public_key=settings.langfuse_public_key.strip(),
            secret_key=settings.langfuse_secret_key.strip(),
            host=settings.langfuse_host.strip() or "https://cloud.langfuse.com",
            tracing_enabled=True,
            environment=settings.app_env,
            release=settings.app_version,
        )
        return cls(client=client)

    def record_generation(
        self,
        *,
        name: str,
        model: str,
        input_tokens: int | None,
        output_tokens: int | None,
        latency_ms: float,
        success: bool,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        if self._client is None:
            return
        usage: dict[str, int] = {}
        if input_tokens is not None:
            usage["input"] = input_tokens
        if output_tokens is not None:
            usage["output"] = output_tokens

        try:
            with self._client.start_as_current_observation(
                name=name,
                as_type="generation",
                model=model,
                usage_details=usage or None,
                level="DEFAULT" if success else "ERROR",
                metadata={"latency_ms": round(latency_ms, 2), **(metadata or {})},
            ):
                pass
        except Exception as exc:
            logger.warning("langfuse_generation_failed err=%s", type(exc).__name__)

    def record_embedding(
        self,
        *,
        model: str,
        batch_size: int,
        latency_ms: float,
        success: bool,
    ) -> None:
        if self._client is None:
            return
        try:
            with self._client.start_as_current_observation(
                name="embed:batch",
                as_type="embedding",
                model=model,
                level="DEFAULT" if success else "ERROR",
                metadata={
                    "batch_size": batch_size,
                    "latency_ms": round(latency_ms, 2),
                },
            ):
                pass
        except Exception as exc:
            logger.warning("langfuse_embedding_failed err=%s", type(exc).__name__)


def build_tracing_recorder(settings: Settings) -> LangfuseRecorder:
    """Create the configured Langfuse recorder (or no-op recorder when disabled)."""
    return LangfuseRecorder.from_settings(settings)
