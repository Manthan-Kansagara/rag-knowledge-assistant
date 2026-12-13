import uuid
from contextlib import contextmanager
from typing import Any

import pytest
from fastapi.testclient import TestClient
from redis.exceptions import RedisError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError
from app.core.observability import LangfuseRecorder, build_tracing_recorder
from app.core.rate_limit import SlidingWindowRateLimiter
from app.llm.base import LLMUnavailableError, Message
from app.llm.traced import TracedEmbedder, TracedLLMClient
from app.models.document import Document, DocumentStatus, DocumentVisibility
from app.models.user import User
from app.services.ingestion_queue import RedisIngestionQueue
from app.services.reranker_service import FlashRankReranker, NoOpReranker, build_reranker
from app.services.retrieval_service import RetrievedChunk, retrieve_chunks_with_candidates
from tests.conftest import FakeEmbedder, FakeLLMClient


class _FakeFlashRankBackend:
    def __init__(self, *, ordered_indices: list[int] | None = None, fail: bool = False) -> None:
        self._ordered_indices = ordered_indices or []
        self._fail = fail
        self.requests: list[tuple[str, list[str]]] = []

    def rerank(self, request: Any) -> list[dict[str, object]]:
        passages = list(getattr(request, "passages", []))
        self.requests.append((str(request.query), [str(p["text"]) for p in passages]))
        if self._fail:
            raise RuntimeError("onnx runtime unavailable")
        results: list[dict[str, object]] = []
        total = max(len(self._ordered_indices), 1)
        for pos, idx in enumerate(self._ordered_indices):
            results.append({"id": idx, "score": round(0.95 - (pos * 0.1 / total), 4)})
        return results


class _FakeRedisPipeline:
    def __init__(self, store: "_FakeRedisClient") -> None:
        self._store = store
        self._ops: list[tuple[str, tuple[Any, ...]]] = []

    def zremrangebyscore(
        self, key: str, min_score: float, max_score: float
    ) -> "_FakeRedisPipeline":
        self._ops.append(("zremrangebyscore", (key, min_score, max_score)))
        return self

    def zcard(self, key: str) -> "_FakeRedisPipeline":
        self._ops.append(("zcard", (key,)))
        return self

    def zadd(self, key: str, mapping: dict[str, float]) -> "_FakeRedisPipeline":
        self._ops.append(("zadd", (key, mapping)))
        return self

    def expire(self, key: str, seconds: int) -> "_FakeRedisPipeline":
        self._ops.append(("expire", (key, seconds)))
        return self

    def execute(self) -> list[Any]:
        if self._store.fail_error is not None:
            raise self._store.fail_error
        results: list[Any] = []
        for op, args in self._ops:
            if op == "zremrangebyscore":
                key, min_s, max_s = args
                zset = self._store.zsets.setdefault(key, {})
                removed = [m for m, s in zset.items() if min_s <= s <= max_s]
                for m in removed:
                    del zset[m]
                results.append(len(removed))
            elif op == "zcard":
                (key,) = args
                results.append(len(self._store.zsets.get(key, {})))
            elif op == "zadd":
                key, mapping = args
                zset = self._store.zsets.setdefault(key, {})
                for member, score in mapping.items():
                    zset[member] = float(score)
                results.append(len(mapping))
            elif op == "expire":
                key, seconds = args
                self._store.ttls[key] = seconds
                results.append(True)
        self._ops.clear()
        return results


class _FakeRedisClient:
    def __init__(self, *, fail_error: Exception | None = None) -> None:
        self.fail_error = fail_error
        self.zsets: dict[str, dict[str, float]] = {}
        self.ttls: dict[str, int] = {}
        self.lists: dict[str, list[str]] = {}

    def pipeline(self) -> _FakeRedisPipeline:
        return _FakeRedisPipeline(self)

    def rpush(self, key: str, value: str) -> int:
        if self.fail_error is not None:
            raise self.fail_error
        items = self.lists.setdefault(key, [])
        items.append(value)
        return len(items)

    def blpop(self, key: str, timeout: int = 0) -> tuple[str, str] | None:
        _ = timeout
        if self.fail_error is not None:
            raise self.fail_error
        items = self.lists.get(key, [])
        if not items:
            return None
        return (key, items.pop(0))


class _FakeLangfuseClient:
    def __init__(self, *, fail: bool = False) -> None:
        self._fail = fail
        self.observations: list[dict[str, Any]] = []

    @contextmanager
    def start_as_current_observation(self, **kwargs: Any):
        if self._fail:
            raise RuntimeError("langfuse ingest failed")
        self.observations.append(kwargs)
        yield self


def _sample_chunk(*, chunk_index: int, content: str, score: float) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=uuid.uuid4(),
        document_id=uuid.uuid4(),
        document_title=f"doc-{chunk_index}.md",
        page_number=1,
        chunk_index=chunk_index,
        content=content,
        score=score,
        rank=chunk_index + 1,
        vector_score=score,
        keyword_score=0.2,
    )


def test_flashrank_reranker_reorders_and_falls_back_on_error() -> None:
    chunks = [
        _sample_chunk(chunk_index=0, content="General overview paragraph.", score=0.81),
        _sample_chunk(chunk_index=1, content="VPN error ERR-5042 remediation steps.", score=0.72),
        _sample_chunk(chunk_index=2, content="Holiday schedule notes.", score=0.68),
    ]
    backend = _FakeFlashRankBackend(ordered_indices=[1, 0, 2])
    reranker = FlashRankReranker(ranker=backend)

    reranked = reranker.rerank(query="ERR-5042 remediation", chunks=chunks, top_k=2)
    assert len(reranked) == 2
    assert reranked[0].chunk_id == chunks[1].chunk_id
    assert reranked[0].rank == 1
    assert reranked[0].score == 0.95
    assert reranked[0].vector_score == 0.72
    assert reranked[1].chunk_id == chunks[0].chunk_id

    failing_reranker = FlashRankReranker(ranker=_FakeFlashRankBackend(fail=True))
    fallback = failing_reranker.rerank(query="ERR-5042 remediation", chunks=chunks, top_k=2)
    assert [c.chunk_id for c in fallback] == [chunks[0].chunk_id, chunks[1].chunk_id]


def test_build_reranker_respects_feature_flag() -> None:
    disabled = Settings(app_env="test", reranker_enabled=False)
    enabled = Settings(app_env="test", reranker_enabled=True)
    assert isinstance(build_reranker(disabled), NoOpReranker)
    assert isinstance(build_reranker(enabled), FlashRankReranker)


def test_retrieve_chunks_expands_candidate_pool_when_reranking(
    db_session: Session,
    regular_user: User,
) -> None:
    from app.models.chunk import Chunk

    doc = Document(
        owner_id=regular_user.id,
        title="Policies",
        original_filename="policies.md",
        stored_filename=f"{uuid.uuid4()}.md",
        file_type="md",
        file_size=120,
        file_hash="a" * 64,
        visibility=DocumentVisibility.SHARED.value,
        status=DocumentStatus.READY.value,
    )
    db_session.add(doc)
    db_session.commit()
    db_session.refresh(doc)

    embedder = FakeEmbedder()
    texts = [
        "Onboarding welcome checklist.",
        "Remote work reimbursement form B-204.",
        "Password reset instructions.",
    ]
    vectors = embedder.embed_texts(texts)
    for idx, (text, vec) in enumerate(zip(texts, vectors, strict=True)):
        db_session.add(
            Chunk(
                document_id=doc.id,
                chunk_index=idx,
                content=text,
                page_number=1,
                char_start=idx * 50,
                char_end=(idx + 1) * 50,
                embedding=vec,
                embedding_model=embedder.model_name,
                token_estimate=10,
            )
        )
    db_session.commit()

    backend = _FakeFlashRankBackend(ordered_indices=[2, 0, 1])
    reranker = FlashRankReranker(ranker=backend)
    settings = Settings(
        app_env="test", retrieval_mode="vector", top_k=2, top_n=3, min_relevance=0.0
    )

    outcome = retrieve_chunks_with_candidates(
        db_session,
        query="onboarding",
        current_user=regular_user,
        embedder=embedder,
        settings=settings,
        reranker=reranker,
    )
    assert len(backend.requests) == 1
    assert len(backend.requests[0][1]) == 3
    assert len(outcome.closest_chunks) == 2


def test_redis_rate_limiter_enforces_429_and_falls_back_on_redis_error() -> None:
    fake_redis = _FakeRedisClient()
    limiter = SlidingWindowRateLimiter(
        max_requests=2,
        window_seconds=60,
        wall_clock=lambda: 1700000000.0,
        redis_client=fake_redis,
    )
    limiter.check("ask:user-1")
    limiter.check("ask:user-1")
    with pytest.raises(AppError) as exc:
        limiter.check("ask:user-1")
    assert exc.value.status_code == 429
    assert "rag:rl:ask:user-1" in fake_redis.zsets

    # Transient Redis outage falls back to in-process sliding window without breaking requests.
    fake_redis.fail_error = RedisError("redis unreachable")
    limiter.check("ask:user-2")
    limiter.check("ask:user-2")
    with pytest.raises(AppError) as local_exc:
        limiter.check("ask:user-2")
    assert local_exc.value.status_code == 429


def test_redis_ingestion_queue_roundtrip_and_upload_routing(
    client: TestClient,
    user_auth_headers: dict[str, str],
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    doc_id = uuid.uuid4()
    fake_redis = _FakeRedisClient()
    queue = RedisIngestionQueue(redis_client=fake_redis)

    assert queue.enqueue(document_id=doc_id, upload_dir="./uploads") is True
    job = queue.dequeue(timeout_seconds=1)
    assert job is not None
    assert job.document_id == doc_id
    assert job.upload_dir == "./uploads"
    assert queue.dequeue(timeout_seconds=1) is None

    broken_queue = RedisIngestionQueue(redis_client=_FakeRedisClient(fail_error=RedisError("down")))
    assert broken_queue.enqueue(document_id=doc_id, upload_dir="./uploads") is False
    assert broken_queue.dequeue(timeout_seconds=1) is None

    from redis.exceptions import TimeoutError as RedisTimeoutError

    timed_out_queue = RedisIngestionQueue(
        redis_client=_FakeRedisClient(fail_error=RedisTimeoutError("socket timeout"))
    )
    assert timed_out_queue.dequeue(timeout_seconds=5) is None

    # Verify upload endpoint pushes to queue when RedisIngestionQueue.from_settings returns a queue.
    routed_queue = RedisIngestionQueue(redis_client=_FakeRedisClient())
    monkeypatch.setattr(
        RedisIngestionQueue, "from_settings", classmethod(lambda cls, s: routed_queue)
    )
    test_settings.ingestion_queue_enabled = True

    response = client.post(
        "/api/v1/documents",
        headers=user_auth_headers,
        files={"file": ("runbook.txt", b"Runbook text body for queue routing.", "text/plain")},
    )
    assert response.status_code == 202
    queued_job = routed_queue.dequeue(timeout_seconds=1)
    assert queued_job is not None
    assert str(queued_job.document_id) == response.json()["id"]


def test_traced_llm_and_embedder_record_metadata_without_raw_prompts() -> None:
    fake_lf = _FakeLangfuseClient()
    recorder = LangfuseRecorder(client=fake_lf)

    llm = TracedLLMClient(FakeLLMClient(), tracer=recorder, fallback_model_name="llama-test")
    llm.generate(
        system="SECRET_SYSTEM_PROMPT",
        messages=[Message(role="user", content="CONFIDENTIAL_USER_QUESTION")],
    )

    embedder = TracedEmbedder(FakeEmbedder(), tracer=recorder)
    embedder.embed_texts(["PRIVATE_DOC_CHUNK_1", "PRIVATE_DOC_CHUNK_2"])

    assert len(fake_lf.observations) == 2
    llm_obs, emb_obs = fake_lf.observations
    assert llm_obs["as_type"] == "generation"
    assert llm_obs["usage_details"] == {"input": 50, "output": 20}
    assert "SECRET_SYSTEM_PROMPT" not in str(llm_obs)
    assert "CONFIDENTIAL_USER_QUESTION" not in str(llm_obs)
    assert emb_obs["as_type"] == "embedding"
    assert emb_obs["metadata"]["batch_size"] == 2
    assert "PRIVATE_DOC_CHUNK" not in str(emb_obs)

    failing_llm = TracedLLMClient(
        FakeLLMClient(fail_with="provider timeout"),
        tracer=recorder,
        fallback_model_name="llama-test",
    )
    with pytest.raises(LLMUnavailableError):
        failing_llm.generate(system="S", messages=[Message(role="user", content="Q")])
    assert fake_lf.observations[-1]["level"] == "ERROR"

    disabled_recorder = build_tracing_recorder(Settings(app_env="test", langfuse_enabled=False))
    assert disabled_recorder.enabled is False
