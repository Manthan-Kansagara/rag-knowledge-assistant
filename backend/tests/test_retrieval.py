import uuid

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.chunk import EMBEDDING_DIMENSION, Chunk
from app.models.document import Document, DocumentStatus, DocumentVisibility
from app.models.user import User
from app.services.retrieval_service import retrieve_chunks, retrieve_vector_chunks
from tests.conftest import FakeEmbedder


def _unit_vec(first: float, second: float = 0.0) -> list[float]:
    vec = [0.0] * EMBEDDING_DIMENSION
    vec[0] = first
    vec[1] = second
    norm = sum(v * v for v in vec) ** 0.5
    return [v / norm for v in vec]


def _seed_doc_with_chunk(
    db: Session,
    *,
    owner: User,
    title: str,
    content: str,
    embedding: list[float],
    visibility: DocumentVisibility = DocumentVisibility.PRIVATE,
    status: DocumentStatus = DocumentStatus.READY,
) -> tuple[Document, Chunk]:
    doc = Document(
        owner_id=owner.id,
        title=title,
        original_filename=f"{title.lower().replace(' ', '_')}.txt",
        stored_filename=f"{uuid.uuid4().hex}.txt",
        file_type="txt",
        file_size=max(1, len(content)),
        file_hash=uuid.uuid4().hex + uuid.uuid4().hex,
        status=status.value,
        visibility=visibility.value,
        page_count=1,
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
        embedding=embedding,
        embedding_model="text-embedding-3-small",
        token_estimate=max(1, len(content) // 4),
    )
    db.add(chunk)
    db.commit()
    return doc, chunk


def test_vector_retrieval_ranks_closest_chunks_first(
    db_session: Session,
    regular_user: User,
) -> None:
    _seed_doc_with_chunk(
        db_session,
        owner=regular_user,
        title="Exact Match",
        content="Exact vector match.",
        embedding=_unit_vec(1.0, 0.0),
    )
    _seed_doc_with_chunk(
        db_session,
        owner=regular_user,
        title="Near Match",
        content="Close vector match.",
        embedding=_unit_vec(0.8, 0.6),
    )
    _seed_doc_with_chunk(
        db_session,
        owner=regular_user,
        title="Orthogonal Match",
        content="Unrelated orthogonal vector.",
        embedding=_unit_vec(0.0, 1.0),
    )

    results = retrieve_vector_chunks(
        db_session,
        query_embedding=_unit_vec(1.0, 0.0),
        current_user=regular_user,
        top_k=3,
        min_relevance=0.5,
    )

    assert [r.document_title for r in results] == ["Exact Match", "Near Match"]
    assert results[0].rank == 1
    assert results[0].score > results[1].score
    assert results[0].score == 1.0


def test_user_cannot_retrieve_other_users_private_chunks(
    db_session: Session,
    regular_user: User,
    second_user: User,
    admin_user: User,
) -> None:
    query_vec = _unit_vec(1.0, 0.0)
    _seed_doc_with_chunk(
        db_session,
        owner=regular_user,
        title="Secret HR Memo",
        content="Confidential executive compensation plan.",
        embedding=query_vec,
        visibility=DocumentVisibility.PRIVATE,
    )

    # Another user querying with the exact matching vector gets nothing.
    other_results = retrieve_vector_chunks(
        db_session,
        query_embedding=query_vec,
        current_user=second_user,
        top_k=5,
    )
    assert other_results == []

    # Admin can still retrieve across all ready documents.
    admin_results = retrieve_vector_chunks(
        db_session,
        query_embedding=query_vec,
        current_user=admin_user,
        top_k=5,
    )
    assert len(admin_results) == 1
    assert admin_results[0].document_title == "Secret HR Memo"


def test_sql_access_filter_runs_before_limit_and_respects_shared_and_status(
    db_session: Session,
    regular_user: User,
    second_user: User,
) -> None:
    # Seed 3 closer private chunks owned by regular_user.
    for idx in range(3):
        _seed_doc_with_chunk(
            db_session,
            owner=regular_user,
            title=f"Private {idx}",
            content=f"Private content {idx}",
            embedding=_unit_vec(1.0, 0.0),
            visibility=DocumentVisibility.PRIVATE,
        )

    # Seed unready documents owned by second_user that must never be returned.
    _seed_doc_with_chunk(
        db_session,
        owner=second_user,
        title="Still Processing",
        content="Should not appear while processing.",
        embedding=_unit_vec(1.0, 0.0),
        status=DocumentStatus.PROCESSING,
    )
    _seed_doc_with_chunk(
        db_session,
        owner=second_user,
        title="Failed Doc",
        content="Should not appear after failure.",
        embedding=_unit_vec(1.0, 0.0),
        status=DocumentStatus.FAILED,
    )

    # Seed second_user's ready chunk with a lower score than regular_user's private chunks.
    _seed_doc_with_chunk(
        db_session,
        owner=second_user,
        title="Second User Ready",
        content="Accessible chunk for second user.",
        embedding=_unit_vec(0.8, 0.6),
        visibility=DocumentVisibility.PRIVATE,
        status=DocumentStatus.READY,
    )

    # With top_k=1, SQL filtering must exclude private/unready docs BEFORE applying LIMIT 1.
    results = retrieve_vector_chunks(
        db_session,
        query_embedding=_unit_vec(1.0, 0.0),
        current_user=second_user,
        top_k=1,
    )
    assert len(results) == 1
    assert results[0].document_title == "Second User Ready"

    # Shared ready documents from regular_user become visible to second_user.
    shared_doc, _ = _seed_doc_with_chunk(
        db_session,
        owner=regular_user,
        title="Shared FAQ",
        content="Shared company policy FAQ.",
        embedding=_unit_vec(1.0, 0.0),
        visibility=DocumentVisibility.SHARED,
        status=DocumentStatus.READY,
    )
    shared_results = retrieve_vector_chunks(
        db_session,
        query_embedding=_unit_vec(1.0, 0.0),
        current_user=second_user,
        top_k=2,
    )
    assert shared_results[0].document_id == shared_doc.id
    assert shared_results[0].document_title == "Shared FAQ"


def test_retrieve_chunks_embeds_query_and_respects_empty_query(
    db_session: Session,
    regular_user: User,
    test_settings: Settings,
    fake_embedder: FakeEmbedder,
) -> None:
    query_text = "What is the remote work stipend?"
    query_vec = fake_embedder.embed_texts([query_text])[0]
    fake_embedder.calls.clear()

    _seed_doc_with_chunk(
        db_session,
        owner=regular_user,
        title="Stipend Guide",
        content="Employees receive a monthly remote work stipend.",
        embedding=query_vec,
    )

    assert (
        retrieve_chunks(
            db_session,
            query="   ",
            current_user=regular_user,
            embedder=fake_embedder,
            settings=test_settings,
        )
        == []
    )
    assert fake_embedder.calls == []

    hits = retrieve_chunks(
        db_session,
        query=query_text,
        current_user=regular_user,
        embedder=fake_embedder,
        settings=test_settings,
    )
    assert len(hits) == 1
    assert hits[0].document_title == "Stipend Guide"
    assert fake_embedder.calls == [[query_text]]
