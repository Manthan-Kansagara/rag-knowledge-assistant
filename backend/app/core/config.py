from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "RAG Knowledge Assistant"
    app_version: str = "0.1.0"
    app_env: str = "development"
    debug: bool = True
    log_level: str = "INFO"

    database_url: str = "postgresql+psycopg://postgres:postgres@localhost:5435/rag_assistant"
    jwt_secret: str = "dev-only-insecure-secret-change-in-production-32bytes"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 7
    refresh_cookie_name: str = "refresh_token"
    refresh_cookie_secure: bool | None = None
    refresh_cookie_samesite: Literal["lax", "strict", "none"] | None = None

    llm_provider: str = "groq"
    llm_model: str = "openai/gpt-oss-20b"
    llm_base_url: str = "https://api.groq.com/openai/v1"
    llm_api_key: str = ""
    llm_timeout_seconds: float = 30.0

    embedding_provider: str = "openai"
    embedding_model: str = "text-embedding-3-small"
    embedding_dimension: int = 1536
    embedding_base_url: str = "https://api.openai.com/v1"
    embedding_api_key: str = ""
    embedding_timeout_seconds: float = 30.0
    embedding_batch_size: int = 64

    upload_dir: str = "./uploads"
    max_upload_bytes: int = 10 * 1024 * 1024
    chunk_size_tokens: int = 600
    chunk_overlap_tokens: int = 80
    retrieval_mode: str = "vector"
    top_n: int = 20
    top_k: int = 5
    min_relevance: float = 0.35

    reranker_enabled: bool = False
    reranker_model: str = "ms-marco-TinyBERT-L-2-v2"
    reranker_cache_dir: str = "./.cache/flashrank"

    redis_url: str = ""
    ingestion_queue_enabled: bool = False

    langfuse_enabled: bool = False
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_host: str = "https://cloud.langfuse.com"

    auth_rate_limit_max_requests: int = 10
    auth_rate_limit_window_seconds: int = 60
    refresh_rate_limit_max_requests: int = 60
    refresh_rate_limit_window_seconds: int = 60
    ask_rate_limit_max_requests: int = 20
    ask_rate_limit_window_seconds: int = 60
    upload_rate_limit_max_requests: int = 10
    upload_rate_limit_window_seconds: int = 60
    max_request_body_bytes: int = 65536
    cors_origins: str = "http://localhost:5173"

    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def effective_cookie_secure(self) -> bool:
        if self.refresh_cookie_secure is not None:
            return self.refresh_cookie_secure
        return self.app_env.lower() == "production"

    @property
    def effective_cookie_samesite(self) -> Literal["lax", "strict", "none"]:
        if self.refresh_cookie_samesite is not None:
            return self.refresh_cookie_samesite
        # Cross-origin deployments (for example Vercel -> Render over HTTPS) require SameSite=None.
        return "none" if self.effective_cookie_secure else "lax"


def validate_startup_settings(settings: Settings) -> None:
    """Fail fast at startup if required configuration is missing or unsafe."""
    if not settings.database_url.strip():
        raise RuntimeError("DATABASE_URL must be set and non-empty.")
    if not settings.jwt_secret.strip():
        raise RuntimeError("JWT_SECRET must be set and non-empty.")
    if settings.embedding_dimension <= 0:
        raise RuntimeError("EMBEDDING_DIMENSION must be positive.")
    if settings.embedding_batch_size <= 0:
        raise RuntimeError("EMBEDDING_BATCH_SIZE must be positive.")
    if settings.retrieval_mode.lower() not in {"vector", "hybrid"}:
        raise RuntimeError("RETRIEVAL_MODE must be 'vector' or 'hybrid'.")
    if settings.top_k <= 0 or settings.top_n < settings.top_k:
        raise RuntimeError("TOP_K must be positive and TOP_N must be >= TOP_K.")
    if (
        settings.auth_rate_limit_max_requests <= 0
        or settings.auth_rate_limit_window_seconds <= 0
        or settings.refresh_rate_limit_max_requests <= 0
        or settings.refresh_rate_limit_window_seconds <= 0
        or settings.ask_rate_limit_max_requests <= 0
        or settings.ask_rate_limit_window_seconds <= 0
        or settings.upload_rate_limit_max_requests <= 0
        or settings.upload_rate_limit_window_seconds <= 0
    ):
        raise RuntimeError("Rate limit counts and windows must be positive.")
    if settings.effective_cookie_samesite == "none" and not settings.effective_cookie_secure:
        raise RuntimeError("REFRESH_COOKIE_SAMESITE='none' requires REFRESH_COOKIE_SECURE=true.")

    if settings.app_env.lower() == "production":
        if settings.debug:
            raise RuntimeError("DEBUG must be false in production.")
        if "postgres:postgres@localhost" in settings.database_url:
            raise RuntimeError("DATABASE_URL cannot use the local dev default in production.")
        if "dev-only-insecure-secret" in settings.jwt_secret or len(settings.jwt_secret) < 32:
            raise RuntimeError("JWT_SECRET must be a strong 32+ character secret in production.")
        origins = settings.cors_origins_list
        if not origins or "*" in origins:
            raise RuntimeError(
                "CORS_ORIGINS must specify explicit origins (not '*') in production."
            )


@lru_cache
def get_settings() -> Settings:
    return Settings()
