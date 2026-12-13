from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.auth import router as auth_router
from app.api.conversations import router as conversations_router
from app.api.documents import router as documents_router
from app.api.health import health_router, root_router
from app.api.knowledge import router as knowledge_router
from app.core.config import Settings, get_settings, validate_startup_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging, request_logging_middleware
from app.core.security_headers import (
    make_body_size_middleware,
    make_security_headers_middleware,
)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    app_settings = settings or get_settings()
    configure_logging(app_settings.log_level)
    validate_startup_settings(app_settings)

    application = FastAPI(
        title=app_settings.app_name,
        version=app_settings.app_version,
        debug=app_settings.debug,
    )

    # Middleware registered last runs outermost, so CORS and security headers wrap all responses.
    # Multipart upload routes need a slightly larger envelope for form boundaries + 10 MB file.
    application.middleware("http")(
        make_body_size_middleware(
            max_bytes=app_settings.max_request_body_bytes,
            max_upload_bytes=app_settings.max_upload_bytes + 65536,
        )
    )
    application.middleware("http")(request_logging_middleware)
    application.middleware("http")(
        make_security_headers_middleware(is_production=app_settings.app_env.lower() == "production")
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=app_settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
    )

    register_exception_handlers(application)

    application.include_router(root_router)
    application.include_router(health_router, prefix="/api/v1")
    application.include_router(auth_router, prefix="/api/v1")
    application.include_router(documents_router, prefix="/api/v1")
    application.include_router(conversations_router, prefix="/api/v1")
    application.include_router(knowledge_router, prefix="/api/v1")

    return application


app = create_app()
