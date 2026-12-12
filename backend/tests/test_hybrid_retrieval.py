import uuid

import pytest
from sqlalchemy.orm import Session

from app.core.config import Settings, validate_startup_settings
from app.models.document import DocumentVisibility
from app.models.user import User
from app.services.retrieval_service import (
    RetrievedChunk,
    fuse_rrf,
    retrieve_chunks_with_candidates,
    retrieve_keyword_chunks,
)
from tests.test_abstention import _FixedQueryEmbedder
from tests.test_retrieval import _seed_doc_with_chunk, _unit_vec


def test_fuse_rrf_boosts_chunks_present_in_both_lists() -> None:
    both_id = uuid.uuid4()
    vec_only_id = uuid.uuid4()
    kw_only_id = uuid.uuid4()
    doc_id = uuid.uuid4()

    vec_hits = [
        RetrievedChunk(
            chunk_id=vec_only_id,
            document_id=doc_id,
            document_title="Doc",
            page_number=1,
            chunk_index=0,
            content="vec only",
            score=0.95,
            rank=1,
            vector_score=0.95,
        ),
        RetrievedChunk(
            chunk_id=both_id,
            document_id=doc_id,
            document_title="Doc",
            page_number=1,
            chunk_index=1,
            content="both match",
            score=0.80,
            rank=2,
            vector_score=0.80,
        ),
    ]
    kw_hits = [
        RetrievedChunk(
            chunk_id=kw_only_id,
            document_id=doc_id,
            document_title="Doc",
            page_number=1,
            chunk_index=2,
            content="kw only",
            score=0.50,
            rank=1,
            keyword_score=0.50,
        ),
        RetrievedChunk(
            chunk_id=both_id,
            document_id=doc_id,
            document_title="Doc",
            page_number=1,
            chunk_index=1,
            content="both match",
            score=0.30,
            rank=2,
            keyword_score=0.30,
        ),
    ]

    fused = fuse_rrf(vec_hits, kw_hits, top_k=3, rrf_k=60)
    assert [item.chunk_id for item in fused] == [both_id, vec_only_id, kw_only_id]
    assert fused[0].rank == 1
    assert fused[0].score == pytest.approx(2.0 / 62.0)
    assert fused[0].vector_score == 0.80
    assert fused[0].keyword_score == 0.30


def test_keyword_search_matches_exact_code_and_enforces_private_isolation(
    db_session: Session,
    regular_user: User,
    second_user: User,
) -> None:
    _seed_doc_with_chunk(
        db_session,
        owner=regular_user,
        title="Incident Runbook",
        content="Error code ERR-5042 indicates the billing webhook queue is paused.",
        embedding=_unit_vec(0.0, 1.0),
        visibility=DocumentVisibility.PRIVATE,
    )

    owner_hits = retrieve_keyword_chunks(
        db_session,
        query="ERR-5042",
        current_user=regular_user,
        top_n=5,
    )
    assert len(owner_hits) == 1
    assert owner_hits[0].document_title == "Incident Runbook"
    assert owner_hits[0].keyword_score is not None and owner_hits[0].keyword_score > 0.0

    other_hits = retrieve_keyword_chunks(
        db_session,
        query="ERR-5042",
        current_user=second_user,
        top_n=5,
    )
    assert other_hits == []


def test_hybrid_mode_rescues_exact_keyword_match_missed_by_vector_threshold(
    db_session: Session,
    regular_user: User,
    test_settings: Settings,
) -> None:
    # Seed exact-term chunk with an orthogonal vector (0.0 cosine similarity to query).
    _seed_doc_with_chunk(
        db_session,
        owner=regular_user,
        title="Release Error Codes",
        content="When encountering ERR-5042, restart the ingestion scheduler.",
        embedding=_unit_vec(0.0, 1.0),
    )
    embedder = _FixedQueryEmbedder(_unit_vec(1.0, 0.0))

    vector_settings = test_settings.model_copy(update={"retrieval_mode": "vector"})
    vector_outcome = retrieve_chunks_with_candidates(
        db_session,
        query="ERR-5042",
        current_user=regular_user,
        embedder=embedder,
        settings=vector_settings,
    )
    assert vector_outcome.relevant_chunks == []

    hybrid_settings = test_settings.model_copy(
        update={"retrieval_mode": "hybrid", "top_n": 10, "top_k": 5}
    )
    hybrid_outcome = retrieve_chunks_with_candidates(
        db_session,
        query="ERR-5042",
        current_user=regular_user,
        embedder=embedder,
        settings=hybrid_settings,
    )
    assert len(hybrid_outcome.relevant_chunks) == 1
    assert hybrid_outcome.relevant_chunks[0].document_title == "Release Error Codes"

    # Unrelated query with low vector similarity and no keyword match still abstains.
    unrelated = retrieve_chunks_with_candidates(
        db_session,
        query="sourdough bread baking temperature",
        current_user=regular_user,
        embedder=embedder,
        settings=hybrid_settings,
    )
    assert unrelated.relevant_chunks == []


def test_startup_validation_rejects_invalid_retrieval_config() -> None:
    bad_mode = Settings(retrieval_mode="bm25")
    with pytest.raises(RuntimeError, match="RETRIEVAL_MODE"):
        validate_startup_settings(bad_mode)

    bad_top_n = Settings(top_k=10, top_n=5)
    with pytest.raises(RuntimeError, match="TOP_N"):
        validate_startup_settings(bad_top_n)
