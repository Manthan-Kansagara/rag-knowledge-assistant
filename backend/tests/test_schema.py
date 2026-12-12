import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.chunk import EMBEDDING_DIMENSION, Chunk
from app.models.conversation import Conversation
from app.models.document import Document, DocumentStatus, DocumentVisibility
from app.models.feedback import Feedback, FeedbackRating
from app.models.message import Message, MessageRole
from app.models.user import User


def test_rag_tables_and_vector_indexes_exist(db_session: Session) -> None:
    inspector = inspect(db_session.bind)
    tables = set(inspector.get_table_names())
    assert {
        "users",
        "refresh_tokens",
        "documents",
        "chunks",
        "conversations",
        "messages",
        "feedback",
    }.issubset(tables)

    chunk_indexes = {idx["name"] for idx in inspector.get_indexes("chunks")}
    assert "ix_chunks_document_id" in chunk_indexes
    assert "ix_chunks_tsv" in chunk_indexes
    assert "ix_chunks_embedding_hnsw" in chunk_indexes


def test_chunk_persists_vector_embedding_and_generated_tsv(
    db_session: Session,
    regular_user: User,
) -> None:
    doc = Document(
        owner_id=regular_user.id,
        title="Employee Handbook",
        original_filename="handbook.pdf",
        stored_filename="uuid-handbook.pdf",
        file_type="pdf",
        file_size=1024,
        file_hash="a" * 64,
        status=DocumentStatus.READY.value,
        visibility=DocumentVisibility.PRIVATE.value,
        page_count=3,
    )
    db_session.add(doc)
    db_session.flush()

    embedding = [0.01] * EMBEDDING_DIMENSION
    chunk = Chunk(
        document_id=doc.id,
        chunk_index=0,
        content="Employees receive twenty paid vacation days each calendar year.",
        page_number=1,
        char_start=0,
        char_end=60,
        embedding=embedding,
        embedding_model="text-embedding-3-small",
        token_estimate=10,
    )
    db_session.add(chunk)
    db_session.commit()

    matched = db_session.execute(
        text(
            "SELECT id FROM chunks WHERE id = :id AND tsv @@ plainto_tsquery('english', 'vacation')"
        ),
        {"id": chunk.id},
    ).scalar_one_or_none()
    assert matched == chunk.id


def test_feedback_enforces_single_rating_per_user_per_message(
    db_session: Session,
    regular_user: User,
) -> None:
    convo = Conversation(user_id=regular_user.id, title="Policy question")
    db_session.add(convo)
    db_session.flush()

    msg = Message(
        conversation_id=convo.id,
        role=MessageRole.ASSISTANT.value,
        content="Vacation policy is listed in section 2 [1].",
        citations=[{"index": 1, "title": "Employee Handbook", "page": 1}],
        abstained=False,
        latency_ms=120,
    )
    db_session.add(msg)
    db_session.flush()

    db_session.add(
        Feedback(
            message_id=msg.id,
            user_id=regular_user.id,
            rating=FeedbackRating.UP.value,
        )
    )
    db_session.commit()

    db_session.add(
        Feedback(
            message_id=msg.id,
            user_id=regular_user.id,
            rating=FeedbackRating.DOWN.value,
        )
    )
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()
