import uuid

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.chunk import Chunk
from app.models.document import Document, DocumentStatus, DocumentVisibility
from app.models.user import User
from tests.conftest import FakeEmbedder


def _insert_doc_chunk(
    db: Session,
    *,
    owner: User,
    title: str,
    visibility: DocumentVisibility,
    content: str,
    embedder: FakeEmbedder,
    doc_status: DocumentStatus = DocumentStatus.READY,
) -> Document:
    doc = Document(
        owner_id=owner.id,
        title=title,
        original_filename=f"{title.lower().replace(' ', '_')}.txt",
        stored_filename=f"{uuid.uuid4()}.txt",
        file_type="txt",
        file_size=max(len(content), 1),
        file_hash=uuid.uuid4().hex + uuid.uuid4().hex,
        status=doc_status.value,
        visibility=visibility.value,
    )
    db.add(doc)
    db.flush()

    chunk = Chunk(
        document_id=doc.id,
        chunk_index=0,
        content=content,
        page_number=1,
        char_start=0,
        char_end=len(content),
        embedding=embedder.embed_texts([content])[0],
        embedding_model=embedder.model_name,
        token_estimate=max(len(content.split()), 1),
    )
    db.add(chunk)
    db.commit()
    return doc


def test_knowledge_search_returns_shared_ready_docs_and_excludes_private_even_for_admin(
    client: TestClient,
    db_session: Session,
    regular_user: User,
    admin_user: User,
    user_auth_headers: dict[str, str],
    admin_auth_headers: dict[str, str],
    fake_embedder: FakeEmbedder,
) -> None:
    shared_doc = _insert_doc_chunk(
        db_session,
        owner=regular_user,
        title="HR Vacation Policy",
        visibility=DocumentVisibility.SHARED,
        content="Employees receive 20 paid vacation days per year.",
        embedder=fake_embedder,
    )
    private_admin_doc = _insert_doc_chunk(
        db_session,
        owner=admin_user,
        title="Private Admin Compensation",
        visibility=DocumentVisibility.PRIVATE,
        content="Secret executive compensation bonus schedule.",
        embedder=fake_embedder,
    )
    _insert_doc_chunk(
        db_session,
        owner=regular_user,
        title="Unfinished Shared Draft",
        visibility=DocumentVisibility.SHARED,
        content="Unfinished processing document should not appear.",
        embedder=fake_embedder,
        doc_status=DocumentStatus.PROCESSING,
    )

    resp = client.post(
        "/api/v1/knowledge/search",
        json={
            "query": "How many paid vacation days do employees receive?",
            "top_k": 5,
            "include_answer": True,
        },
        headers=user_auth_headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["abstained"] is False
    assert "20 paid vacation days" in body["answer"]
    cited_doc_ids = {item["document_id"] for item in body["citations"]}
    assert str(shared_doc.id) in cited_doc_ids
    assert str(private_admin_doc.id) not in cited_doc_ids

    # Even an admin querying for keywords in their own private doc must not retrieve it
    # via /knowledge/search.
    admin_resp = client.post(
        "/api/v1/knowledge/search",
        json={
            "query": "Secret executive compensation bonus schedule",
            "top_k": 5,
            "include_answer": False,
        },
        headers=admin_auth_headers,
    )
    assert admin_resp.status_code == 200
    admin_cited_ids = {item["document_id"] for item in admin_resp.json()["citations"]}
    assert str(private_admin_doc.id) not in admin_cited_ids


def test_knowledge_search_chunks_only_and_abstains_when_empty(
    client: TestClient,
    user_auth_headers: dict[str, str],
) -> None:
    empty_resp = client.post(
        "/api/v1/knowledge/search",
        json={"query": "nonexistent runbook topic", "top_k": 3, "include_answer": False},
        headers=user_auth_headers,
    )
    assert empty_resp.status_code == 200
    data = empty_resp.json()
    assert data["abstained"] is True
    assert data["answer"] is None
    assert data["citations"] == []


def test_knowledge_search_requires_auth_and_validates_query(
    client: TestClient,
    user_auth_headers: dict[str, str],
) -> None:
    unauth = client.post("/api/v1/knowledge/search", json={"query": "vacation policy"})
    assert unauth.status_code == 401

    invalid = client.post(
        "/api/v1/knowledge/search",
        json={"query": "hi"},
        headers=user_auth_headers,
    )
    assert invalid.status_code == 422
