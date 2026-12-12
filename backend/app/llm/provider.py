import json
import time
from collections.abc import Callable
from typing import Any

import httpx
from pydantic import BaseModel, ValidationError

from app.core.logging import get_logger, request_id_ctx
from app.llm.base import LLMClient, LLMResult, LLMUnavailableError, Message

logger = get_logger("app.llm")

TRANSIENT_STATUS_CODES = frozenset({429, 500, 502, 503, 504})


def _strip_json_fences(raw: str) -> str:
    text = raw.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        return "\n".join(lines).strip()
    return text


class OpenAICompatibleLLMClient(LLMClient):
    """HTTP LLM client compatible with Groq and OpenAI Chat Completions APIs."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        max_retries: int = 2,
        sleep_fn: Callable[[float], None] = time.sleep,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._endpoint = f"{base_url.rstrip('/')}/chat/completions"
        self._api_key = api_key
        self._model = model
        self._max_retries = max_retries
        self._sleep = sleep_fn
        self._transport = transport

    def _call_http(
        self,
        *,
        payload: dict[str, Any],
        timeout_s: float,
    ) -> tuple[str, int | None, int | None]:
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        last_error: Exception | None = None

        with httpx.Client(timeout=timeout_s, transport=self._transport) as client:
            for attempt in range(self._max_retries + 1):
                try:
                    response = client.post(self._endpoint, headers=headers, json=payload)
                except (httpx.TimeoutException, httpx.RequestError) as exc:
                    last_error = exc
                    if attempt < self._max_retries:
                        self._sleep(0.25 * (2**attempt))
                        continue
                    raise LLMUnavailableError("LLM request timed out or failed.") from exc

                if response.status_code in TRANSIENT_STATUS_CODES:
                    last_error = LLMUnavailableError(
                        f"LLM upstream returned status {response.status_code}."
                    )
                    if attempt < self._max_retries:
                        self._sleep(0.25 * (2**attempt))
                        continue
                    raise last_error

                if response.status_code >= 400:
                    # Do not retry non-transient 4xx client errors (400/401/403/404).
                    raise LLMUnavailableError(
                        f"LLM request rejected with status {response.status_code}."
                    )

                try:
                    data = response.json()
                    choices = data.get("choices") or []
                    content = choices[0]["message"]["content"]
                except (ValueError, KeyError, IndexError, TypeError) as exc:
                    raise LLMUnavailableError("Malformed response from LLM provider.") from exc

                if not isinstance(content, str):
                    raise LLMUnavailableError("LLM response content was not text.")

                usage = data.get("usage") or {}
                input_tokens = usage.get("prompt_tokens")
                output_tokens = usage.get("completion_tokens")
                return (
                    content,
                    int(input_tokens) if isinstance(input_tokens, int) else None,
                    int(output_tokens) if isinstance(output_tokens, int) else None,
                )

        raise LLMUnavailableError("LLM call failed.") from last_error

    def generate(
        self,
        *,
        system: str,
        messages: list[Message],
        response_schema: type[BaseModel] | None = None,
        timeout_s: float = 30,
    ) -> LLMResult:
        if not self._api_key.strip():
            raise LLMUnavailableError("LLM API key is not configured.")

        start = time.perf_counter()
        conversation: list[dict[str, str]] = [{"role": "system", "content": system}]
        conversation.extend({"role": m.role, "content": m.content} for m in messages)

        total_in = 0
        total_out = 0
        has_in = False
        has_out = False
        max_validation_attempts = 2 if response_schema is not None else 1
        last_validation_error: Exception | None = None

        for val_attempt in range(max_validation_attempts):
            payload: dict[str, Any] = {
                "model": self._model,
                "messages": conversation,
                "temperature": 0.1,
            }
            if response_schema is not None:
                payload["response_format"] = {"type": "json_object"}

            try:
                content, in_tok, out_tok = self._call_http(payload=payload, timeout_s=timeout_s)
            except LLMUnavailableError:
                latency_ms = round((time.perf_counter() - start) * 1000, 2)
                logger.warning(
                    "llm_call model=%s request_id=%s latency_ms=%s success=false",
                    self._model,
                    request_id_ctx.get(),
                    latency_ms,
                )
                raise

            if in_tok is not None:
                total_in += in_tok
                has_in = True
            if out_tok is not None:
                total_out += out_tok
                has_out = True

            if response_schema is None:
                latency_ms = round((time.perf_counter() - start) * 1000, 2)
                logger.info(
                    "llm_call model=%s request_id=%s latency_ms=%s "
                    "input_tokens=%s output_tokens=%s success=true",
                    self._model,
                    request_id_ctx.get(),
                    latency_ms,
                    total_in if has_in else "-",
                    total_out if has_out else "-",
                )
                return LLMResult(
                    content=content,
                    model=self._model,
                    input_tokens=total_in if has_in else None,
                    output_tokens=total_out if has_out else None,
                    latency_ms=latency_ms,
                )

            try:
                raw_json = json.loads(_strip_json_fences(content))
                parsed = response_schema.model_validate(raw_json)
                latency_ms = round((time.perf_counter() - start) * 1000, 2)
                logger.info(
                    "llm_call model=%s request_id=%s latency_ms=%s "
                    "input_tokens=%s output_tokens=%s success=true",
                    self._model,
                    request_id_ctx.get(),
                    latency_ms,
                    total_in if has_in else "-",
                    total_out if has_out else "-",
                )
                return LLMResult(
                    content=content,
                    model=self._model,
                    input_tokens=total_in if has_in else None,
                    output_tokens=total_out if has_out else None,
                    latency_ms=latency_ms,
                    parsed=parsed,
                )
            except (json.JSONDecodeError, ValidationError) as exc:
                last_validation_error = exc
                if val_attempt + 1 < max_validation_attempts:
                    # Retry once telling the model what validation error occurred.
                    conversation.append({"role": "assistant", "content": content})
                    conversation.append(
                        {
                            "role": "user",
                            "content": (
                                f"Your previous JSON failed validation: {exc}. "
                                "Return only valid JSON matching the required schema."
                            ),
                        }
                    )
                    continue

        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        logger.warning(
            "llm_call model=%s request_id=%s latency_ms=%s "
            "input_tokens=%s output_tokens=%s success=false reason=validation_failed",
            self._model,
            request_id_ctx.get(),
            latency_ms,
            total_in if has_in else "-",
            total_out if has_out else "-",
        )
        raise LLMUnavailableError("LLM output failed schema validation.") from last_validation_error
