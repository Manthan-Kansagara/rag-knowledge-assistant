import json
import uuid
from dataclasses import dataclass
from typing import Any

from redis import Redis
from redis.exceptions import RedisError
from redis.exceptions import TimeoutError as RedisTimeoutError

from app.core.config import Settings
from app.core.logging import get_logger

logger = get_logger("app.ingestion_queue")
DEFAULT_QUEUE_NAME = "rag:ingestion_jobs"


@dataclass(frozen=True)
class IngestionJob:
    document_id: uuid.UUID
    upload_dir: str


class RedisIngestionQueue:
    """Redis list queue decoupling PDF/DOCX parsing & embedding from HTTP uploads."""

    def __init__(
        self,
        *,
        redis_client: Any,
        queue_name: str = DEFAULT_QUEUE_NAME,
    ) -> None:
        self._redis = redis_client
        self._queue_name = queue_name

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        *,
        for_worker: bool = False,
    ) -> "RedisIngestionQueue | None":
        if not settings.ingestion_queue_enabled or not settings.redis_url.strip():
            return None
        # Worker BLPOP blocks up to 5s, so give the socket >5s to avoid racing Redis's server timer.
        client = Redis.from_url(
            settings.redis_url.strip(),
            decode_responses=True,
            socket_connect_timeout=5.0,
            socket_timeout=15.0 if for_worker else 5.0,
        )
        return cls(redis_client=client)

    def enqueue(self, *, document_id: uuid.UUID, upload_dir: str) -> bool:
        """Push an ingestion job onto Redis; return False on transient Redis errors."""
        payload = json.dumps(
            {
                "document_id": str(document_id),
                "upload_dir": upload_dir,
            }
        )
        try:
            self._redis.rpush(self._queue_name, payload)
            return True
        except RedisError as exc:
            logger.warning("redis_enqueue_failed err=%s", type(exc).__name__)
            return False

    def dequeue(self, *, timeout_seconds: int = 5) -> IngestionJob | None:
        """Pop one queued ingestion job using blocking pop (or return None on timeout)."""
        try:
            item = self._redis.blpop(self._queue_name, timeout=timeout_seconds)
        except RedisTimeoutError:
            return None
        except RedisError as exc:
            logger.warning("redis_dequeue_failed err=%s", type(exc).__name__)
            return None
        if not item:
            return None
        _, raw_payload = item
        data = json.loads(raw_payload)
        return IngestionJob(
            document_id=uuid.UUID(data["document_id"]),
            upload_dir=str(data["upload_dir"]),
        )
