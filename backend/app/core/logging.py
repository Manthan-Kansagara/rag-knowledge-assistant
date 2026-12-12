import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from contextvars import ContextVar

from fastapi import Request, Response

request_id_ctx: ContextVar[str] = ContextVar("request_id", default="-")


def configure_logging(log_level: str) -> None:
    """Configure application logging in a simple key=value readable format."""
    level = getattr(logging, log_level.upper(), logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s level=%(levelname)s logger=%(name)s %(message)s",
        force=True,
    )


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)


async def request_logging_middleware(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    """Attach X-Request-ID and emit a structured access log per request."""
    incoming_id = request.headers.get("X-Request-ID", "").strip()
    # Limit external header length so logs cannot be polluted by oversized headers.
    request_id = incoming_id[:64] if incoming_id else str(uuid.uuid4())
    request.state.request_id = request_id
    token = request_id_ctx.set(request_id)

    start = time.perf_counter()
    logger = get_logger("app.http")

    try:
        response = await call_next(request)
    except Exception:
        duration_ms = round((time.perf_counter() - start) * 1000, 2)
        user_id = getattr(request.state, "user_id", "-")
        logger.exception(
            "request_id=%s user_id=%s method=%s route=%s status=500 duration_ms=%s",
            request_id,
            user_id,
            request.method,
            request.url.path,
            duration_ms,
        )
        request_id_ctx.reset(token)
        raise

    duration_ms = round((time.perf_counter() - start) * 1000, 2)
    user_id = getattr(request.state, "user_id", "-")
    response.headers["X-Request-ID"] = request_id
    logger.info(
        "request_id=%s user_id=%s method=%s route=%s status=%s duration_ms=%s",
        request_id,
        user_id,
        request.method,
        request.url.path,
        response.status_code,
        duration_ms,
    )
    request_id_ctx.reset(token)
    return response
