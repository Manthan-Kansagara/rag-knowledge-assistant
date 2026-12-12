from collections.abc import Awaitable, Callable

from fastapi import Request, Response
from fastapi.responses import JSONResponse

from app.core.errors import error_payload


def make_security_headers_middleware(
    *,
    is_production: bool,
) -> Callable[[Request, Callable[[Request], Awaitable[Response]]], Awaitable[Response]]:
    """Create middleware attaching standard HTTP security headers."""

    async def security_headers_middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Permissions-Policy",
            "camera=(), microphone=(), geolocation=()",
        )
        if is_production:
            response.headers.setdefault(
                "Strict-Transport-Security",
                "max-age=31536000; includeSubDomains",
            )
        return response

    return security_headers_middleware


def make_body_size_middleware(
    *,
    max_bytes: int,
) -> Callable[[Request, Callable[[Request], Awaitable[Response]]], Awaitable[Response]]:
    """Reject oversized HTTP request bodies with a standard 413 JSON error."""

    async def body_size_middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        content_length = request.headers.get("Content-Length")
        if content_length is not None:
            try:
                if int(content_length) > max_bytes:
                    return JSONResponse(
                        status_code=413,
                        content=error_payload(
                            "CONTENT_TOO_LARGE",
                            f"Request body exceeds maximum size of {max_bytes} bytes.",
                        ),
                    )
            except ValueError:
                return JSONResponse(
                    status_code=400,
                    content=error_payload(
                        "INVALID_CONTENT_LENGTH", "Invalid Content-Length header."
                    ),
                )

        body = await request.body()
        if len(body) > max_bytes:
            return JSONResponse(
                status_code=413,
                content=error_payload(
                    "CONTENT_TOO_LARGE",
                    f"Request body exceeds maximum size of {max_bytes} bytes.",
                ),
            )
        return await call_next(request)

    return body_size_middleware
