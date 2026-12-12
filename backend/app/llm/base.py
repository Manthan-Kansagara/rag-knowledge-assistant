from dataclasses import dataclass
from typing import Literal, Protocol

from pydantic import BaseModel


class LLMUnavailableError(Exception):
    """Raised when the LLM call fails, times out, or returns invalid output."""


@dataclass(frozen=True)
class Message:
    role: Literal["system", "user", "assistant"]
    content: str


@dataclass(frozen=True)
class LLMResult:
    content: str
    model: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    latency_ms: float = 0.0
    parsed: BaseModel | None = None


class LLMClient(Protocol):
    """Abstract interface for LLM text and structured JSON generation."""

    def generate(
        self,
        *,
        system: str,
        messages: list[Message],
        response_schema: type[BaseModel] | None = None,
        timeout_s: float = 30,
    ) -> LLMResult: ...
