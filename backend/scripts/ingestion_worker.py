from pathlib import Path

from app.api.deps import get_embedder, get_session_factory
from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.services.ingestion_queue import RedisIngestionQueue
from app.services.ingestion_service import ingest_document

logger = get_logger("scripts.ingestion_worker")


def run_worker(*, once: bool = False) -> None:
    """Consume queued document ingestion jobs from Redis and process them."""
    settings = get_settings()
    configure_logging(settings.log_level)
    queue = RedisIngestionQueue.from_settings(settings, for_worker=True)
    if queue is None:
        raise RuntimeError(
            "Redis ingestion worker requires REDIS_URL and INGESTION_QUEUE_ENABLED=true."
        )

    embedder = get_embedder(settings)
    session_factory = get_session_factory()
    logger.info("ingestion_worker_started")

    while True:
        job = queue.dequeue(timeout_seconds=1 if once else 5)
        if job is not None:
            logger.info("ingestion_worker_processing document_id=%s", job.document_id)
            ingest_document(
                document_id=job.document_id,
                upload_dir=Path(job.upload_dir),
                settings=settings,
                embedder=embedder,
                session_factory=session_factory,
            )
        if once:
            break


if __name__ == "__main__":
    run_worker()
