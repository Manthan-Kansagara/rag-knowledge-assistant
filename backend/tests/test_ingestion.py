import json
import os
import uuid

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.llm.embeddings import EmbedderError, OpenAIEmbedder
from app.models.chunk import EMBEDDING_DIMENSION, Chunk
from app.models.document import DocumentStatus
from tests.conftest import FakeEmbedder
from tests.test_parsing_chunking import _build_minimal_pdf


def test_openai_embedder_parses_vectors_and_sorts_by_index() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/embeddings")
        assert request.headers["Authorization"] == "Bearer test-key"
        body = json.loads(request.content)
        assert body["model"] == "text-embedding-3-small"
        assert body["input"] == ["first", "second"]
        return httpx.Response(
            200,
            json={
                "data": [
                    {"index": 1, "embedding": [0.2, 0.4, 0.6]},
                    {"index": 0, "embedding": [0.1, 0.3, 0.5]},
                ],
                "usage": {"total_tokens": 12},
            },
        )

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    embedder = OpenAIEmbedder(
        base_url="https://api.openai.com/v1",
        api_key="test-key",
        model="text-embedding-3-small",
        dimension=3,
        http_client=http_client,
    )

    vectors = embedder.embed_texts(["first", "second"])
    assert vectors == [[0.1, 0.3, 0.5], [0.2, 0.4, 0.6]]


def test_openai_embedder_retries_transient_errors_but_not_4xx() -> None:
    attempts = 0

    def transient_then_ok(_request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            return httpx.Response(429, json={"error": "rate_limited"})
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [1.0, 0.0]}]})

    sleep_calls: list[float] = []
    embedder = OpenAIEmbedder(
        base_url="https://api.openai.com/v1",
        api_key="test-key",
        model="text-embedding-3-small",
        dimension=2,
        http_client=httpx.Client(transport=httpx.MockTransport(transient_then_ok)),
        sleep_fn=sleep_calls.append,
    )

    assert embedder.embed_texts(["hello"]) == [[1.0, 0.0]]
    assert attempts == 3
    assert sleep_calls == [0.5, 1.0]

    bad_attempts = 0

    def client_error(_request: httpx.Request) -> httpx.Response:
        nonlocal bad_attempts
        bad_attempts += 1
        return httpx.Response(400, json={"error": "bad_request"})

    bad_embedder = OpenAIEmbedder(
        base_url="https://api.openai.com/v1",
        api_key="test-key",
        model="text-embedding-3-small",
        dimension=2,
        http_client=httpx.Client(transport=httpx.MockTransport(client_error)),
        sleep_fn=sleep_calls.append,
    )
    with pytest.raises(EmbedderError, match="status 400"):
        bad_embedder.embed_texts(["hello"])
    assert bad_attempts == 1


def test_openai_embedder_validates_key_and_dimension() -> None:
    missing_key = OpenAIEmbedder(
        base_url="https://api.openai.com/v1",
        api_key="",
        model="text-embedding-3-small",
        dimension=3,
    )
    with pytest.raises(EmbedderError, match="not configured"):
        missing_key.embed_texts(["hello"])

    wrong_dim_client = httpx.Client(
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.1, 0.2]}]})
        )
    )
    wrong_dim = OpenAIEmbedder(
        base_url="https://api.openai.com/v1",
        api_key="test-key",
        model="text-embedding-3-small",
        dimension=3,
        http_client=wrong_dim_client,
    )
    with pytest.raises(EmbedderError, match="dimension 3"):
        wrong_dim.embed_texts(["hello"])


def test_upload_runs_background_ingestion_and_marks_document_ready(
    client: TestClient,
    db_session: Session,
    user_auth_headers: dict[str, str],
    fake_embedder: FakeEmbedder,
) -> None:
    pdf_bytes = _build_minimal_pdf(
        [
            "Page one covers remote work stipend rules.",
            "Page two covers annual hardware refresh policy.",
        ]
    )
    upload_resp = client.post(
        "/api/v1/documents",
        headers=user_auth_headers,
        files={"file": ("policies.pdf", pdf_bytes, "application/pdf")},
    )
    assert upload_resp.status_code == 202
    assert upload_resp.json()["status"] == "processing"
    doc_id = uuid.UUID(upload_resp.json()["id"])

    doc_resp = client.get(f"/api/v1/documents/{doc_id}", headers=user_auth_headers)
    assert doc_resp.status_code == 200
    doc_body = doc_resp.json()
    assert doc_body["status"] == DocumentStatus.READY.value
    assert doc_body["error_message"] is None
    assert doc_body["page_count"] == 2

    chunks = list(
        db_session.scalars(
            select(Chunk).where(Chunk.document_id == doc_id).order_by(Chunk.chunk_index)
        ).all()
    )
    assert len(chunks) == 2
    assert chunks[0].page_number == 1
    assert chunks[1].page_number == 2
    assert chunks[0].embedding_model == fake_embedder.model_name
    assert len(chunks[0].embedding) == EMBEDDING_DIMENSION
    assert len(fake_embedder.calls) == 1
    assert len(fake_embedder.calls[0]) == 2


def test_ingestion_embeds_chunks_in_configured_batches(
    client: TestClient,
    db_session: Session,
    user_auth_headers: dict[str, str],
    test_settings: Settings,
    fake_embedder: FakeEmbedder,
) -> None:
    original_chunk_size = test_settings.chunk_size_tokens
    original_overlap = test_settings.chunk_overlap_tokens
    original_batch = test_settings.embedding_batch_size
    test_settings.chunk_size_tokens = 20
    test_settings.chunk_overlap_tokens = 0
    test_settings.embedding_batch_size = 2
    try:
        paragraphs = [f"Paragraph {idx} explains policy item number {idx}." for idx in range(5)]
        payload = "\n\n".join(paragraphs).encode("utf-8")
        resp = client.post(
            "/api/v1/documents",
            headers=user_auth_headers,
            files={"file": ("batched.txt", payload, "text/plain")},
        )
        assert resp.status_code == 202
        doc_id = uuid.UUID(resp.json()["id"])
    finally:
        test_settings.chunk_size_tokens = original_chunk_size
        test_settings.chunk_overlap_tokens = original_overlap
        test_settings.embedding_batch_size = original_batch

    chunks = list(db_session.scalars(select(Chunk).where(Chunk.document_id == doc_id)).all())
    assert len(chunks) == 5
    assert [len(call) for call in fake_embedder.calls] == [2, 2, 1]


def test_ingestion_marks_document_failed_on_parse_or_embedder_error(
    client: TestClient,
    db_session: Session,
    user_auth_headers: dict[str, str],
    fake_embedder: FakeEmbedder,
) -> None:
    blank_pdf = _build_minimal_pdf(["   "])
    parse_fail_resp = client.post(
        "/api/v1/documents",
        headers=user_auth_headers,
        files={"file": ("scanned.pdf", blank_pdf, "application/pdf")},
    )
    assert parse_fail_resp.status_code == 202
    parse_fail_id = parse_fail_resp.json()["id"]

    parse_doc = client.get(f"/api/v1/documents/{parse_fail_id}", headers=user_auth_headers).json()
    assert parse_doc["status"] == DocumentStatus.FAILED.value
    assert "no extractable text" in parse_doc["error_message"]

    fake_embedder.fail_with = "Embedding provider timed out or was unreachable."
    embed_fail_resp = client.post(
        "/api/v1/documents",
        headers=user_auth_headers,
        files={"file": ("valid.md", b"# Guide\nSome content to embed.", "text/markdown")},
    )
    assert embed_fail_resp.status_code == 202
    embed_fail_id = uuid.UUID(embed_fail_resp.json()["id"])

    embed_doc = client.get(f"/api/v1/documents/{embed_fail_id}", headers=user_auth_headers).json()
    assert embed_doc["status"] == DocumentStatus.FAILED.value
    assert embed_doc["error_message"] == "Embedding provider timed out or was unreachable."
    orphan_chunks = list(
        db_session.scalars(select(Chunk).where(Chunk.document_id == embed_fail_id)).all()
    )
    assert orphan_chunks == []


@pytest.mark.live
@pytest.mark.skipif(
    os.getenv("RUN_LIVE_EMBEDDING_TESTS") != "1" or not os.getenv("EMBEDDING_API_KEY"),
    reason="Live embedding test requires RUN_LIVE_EMBEDDING_TESTS=1 and EMBEDDING_API_KEY.",
)
def test_live_openai_embedding_smoke() -> None:
    embedder = OpenAIEmbedder(
        base_url=os.getenv("EMBEDDING_BASE_URL", "https://api.openai.com/v1"),
        api_key=os.environ["EMBEDDING_API_KEY"],
        model=os.getenv("EMBEDDING_MODEL", "text-embedding-3-small"),
        dimension=int(os.getenv("EMBEDDING_DIMENSION", str(EMBEDDING_DIMENSION))),
    )
    vectors = embedder.embed_texts(["RAG knowledge assistant smoke test."])
    assert len(vectors) == 1
    assert len(vectors[0]) == embedder.dimension
