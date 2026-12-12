import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError
from app.db.base import utc_now
from app.llm.base import LLMClient
from app.llm.base import Message as LLMMessage
from app.llm.embeddings import Embedder
from app.models.conversation import Conversation
from app.models.feedback import Feedback, FeedbackRating
from app.models.message import Message, MessageRole
from app.models.user import User
from app.schemas.conversation import (
    ConversationResponse,
    FeedbackRequest,
    MessageResponse,
)
from app.schemas.qa import CitationItem
from app.services.qa_service import answer_question
from app.services.reranker_service import Reranker

DEFAULT_CONVERSATION_TITLE = "New conversation"
HISTORY_WINDOW_MESSAGES = 6
_MAX_RETRIEVAL_QUERY_CHARS = 500


def _get_owned_conversation(
    db: Session,
    *,
    conversation_id: uuid.UUID,
    current_user: User,
) -> Conversation:
    conversation = db.get(Conversation, conversation_id)
    if conversation is None:
        raise AppError(
            status_code=404,
            code="CONVERSATION_NOT_FOUND",
            message="Conversation not found.",
        )
    if conversation.user_id != current_user.id:
        raise AppError(
            status_code=403,
            code="FORBIDDEN",
            message="You do not have access to this conversation.",
        )
    return conversation


def create_conversation(
    db: Session,
    *,
    current_user: User,
    title: str | None,
) -> Conversation:
    """Create a new conversation owned by the authenticated user."""
    conversation = Conversation(
        user_id=current_user.id,
        title=title or DEFAULT_CONVERSATION_TITLE,
    )
    db.add(conversation)
    db.commit()
    db.refresh(conversation)
    return conversation


def list_conversations(
    db: Session,
    *,
    current_user: User,
    limit: int,
    offset: int,
) -> tuple[list[Conversation], int]:
    """List conversations belonging to the current user, newest first."""
    count_stmt = (
        select(func.count())
        .select_from(Conversation)
        .where(Conversation.user_id == current_user.id)
    )
    total = db.scalar(count_stmt) or 0

    stmt = (
        select(Conversation)
        .where(Conversation.user_id == current_user.id)
        .order_by(Conversation.updated_at.desc(), Conversation.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    items = list(db.scalars(stmt).all())
    return items, total


def _message_to_response(
    msg: Message,
    user_feedback: FeedbackRating | None = None,
) -> MessageResponse:
    citations = [CitationItem.model_validate(item) for item in (msg.citations or [])]
    debug = msg.retrieval_debug or {}
    raw_closest = debug.get("closest_sources") if isinstance(debug, dict) else None
    closest_sources = (
        [CitationItem.model_validate(item) for item in raw_closest]
        if isinstance(raw_closest, list)
        else []
    )
    return MessageResponse(
        id=msg.id,
        conversation_id=msg.conversation_id,
        role=MessageRole(msg.role),
        content=msg.content,
        citations=citations,
        closest_sources=closest_sources,
        abstained=msg.abstained,
        latency_ms=msg.latency_ms,
        user_feedback=user_feedback,
        created_at=msg.created_at,
    )


def get_conversation_detail(
    db: Session,
    *,
    conversation_id: uuid.UUID,
    current_user: User,
) -> tuple[Conversation, list[MessageResponse]]:
    """Return a conversation with its ordered messages and the user's feedback ratings."""
    conversation = _get_owned_conversation(
        db,
        conversation_id=conversation_id,
        current_user=current_user,
    )
    messages = list(
        db.scalars(
            select(Message)
            .where(Message.conversation_id == conversation.id)
            .order_by(Message.created_at.asc(), Message.id.asc())
        ).all()
    )

    msg_ids = [m.id for m in messages]
    feedback_by_msg: dict[uuid.UUID, FeedbackRating] = {}
    if msg_ids:
        feedback_rows = db.scalars(
            select(Feedback).where(
                Feedback.message_id.in_(msg_ids),
                Feedback.user_id == current_user.id,
            )
        ).all()
        for row in feedback_rows:
            feedback_by_msg[row.message_id] = FeedbackRating(row.rating)

    rendered = [_message_to_response(m, feedback_by_msg.get(m.id)) for m in messages]
    return conversation, rendered


def _build_retrieval_query(recent_messages: list[Message], current_question: str) -> str:
    """Augment follow-up queries with the previous user question without an extra LLM call."""
    prior_user_turns = [
        msg.content.strip()
        for msg in recent_messages
        if msg.role == MessageRole.USER.value and msg.content.strip()
    ]
    if not prior_user_turns:
        return current_question
    combined = f"{prior_user_turns[-1]}\n{current_question}"
    return combined[:_MAX_RETRIEVAL_QUERY_CHARS]


def ask_in_conversation(
    db: Session,
    *,
    conversation_id: uuid.UUID,
    current_user: User,
    question: str,
    embedder: Embedder,
    llm_client: LLMClient,
    settings: Settings,
    reranker: Reranker | None = None,
) -> tuple[ConversationResponse, MessageResponse, MessageResponse]:
    """Run RAG for a question in a conversation and persist both turns atomically."""
    conversation = _get_owned_conversation(
        db,
        conversation_id=conversation_id,
        current_user=current_user,
    )

    recent_desc = list(
        db.scalars(
            select(Message)
            .where(Message.conversation_id == conversation.id)
            .order_by(Message.created_at.desc(), Message.id.desc())
            .limit(HISTORY_WINDOW_MESSAGES)
        ).all()
    )
    recent_messages = list(reversed(recent_desc))

    llm_history = [
        LLMMessage(
            role="user" if msg.role == MessageRole.USER.value else "assistant",
            content=msg.content,
        )
        for msg in recent_messages
    ]
    retrieval_query = _build_retrieval_query(recent_messages, question)

    answer_result = answer_question(
        db=db,
        question=question,
        retrieval_query=retrieval_query,
        current_user=current_user,
        embedder=embedder,
        llm_client=llm_client,
        settings=settings,
        history=llm_history,
        reranker=reranker,
    )

    user_msg = Message(
        conversation_id=conversation.id,
        role=MessageRole.USER.value,
        content=question,
        abstained=False,
    )
    assistant_msg = Message(
        conversation_id=conversation.id,
        role=MessageRole.ASSISTANT.value,
        content=answer_result.answer,
        citations=[c.model_dump(mode="json") for c in answer_result.citations],
        abstained=answer_result.abstained,
        latency_ms=answer_result.latency_ms,
        retrieval_debug={
            "retrieval_mode": settings.retrieval_mode,
            "retrieval_query": retrieval_query,
            "closest_sources": [c.model_dump(mode="json") for c in answer_result.closest_sources],
        },
    )

    if conversation.title == DEFAULT_CONVERSATION_TITLE:
        conversation.title = question[:80]
    conversation.updated_at = utc_now()

    db.add(user_msg)
    db.add(assistant_msg)
    db.commit()
    db.refresh(conversation)
    db.refresh(user_msg)
    db.refresh(assistant_msg)

    return (
        ConversationResponse.model_validate(conversation),
        _message_to_response(user_msg),
        _message_to_response(assistant_msg),
    )


def submit_feedback(
    db: Session,
    *,
    message_id: uuid.UUID,
    current_user: User,
    payload: FeedbackRequest,
) -> Feedback:
    """Create or update thumbs up/down feedback on an assistant message."""
    message = db.get(Message, message_id)
    if message is None:
        raise AppError(
            status_code=404,
            code="MESSAGE_NOT_FOUND",
            message="Message not found.",
        )

    conversation = db.get(Conversation, message.conversation_id)
    if conversation is None or conversation.user_id != current_user.id:
        raise AppError(
            status_code=403,
            code="FORBIDDEN",
            message="You cannot rate messages in another user's conversation.",
        )

    if message.role != MessageRole.ASSISTANT.value:
        raise AppError(
            status_code=400,
            code="INVALID_FEEDBACK_TARGET",
            message="Feedback can only be submitted on assistant messages.",
        )

    existing = db.scalar(
        select(Feedback).where(
            Feedback.message_id == message.id,
            Feedback.user_id == current_user.id,
        )
    )
    if existing is not None:
        existing.rating = payload.rating.value
        existing.comment = payload.comment
        db.commit()
        db.refresh(existing)
        return existing

    feedback = Feedback(
        message_id=message.id,
        user_id=current_user.id,
        rating=payload.rating.value,
        comment=payload.comment,
    )
    db.add(feedback)
    db.commit()
    db.refresh(feedback)
    return feedback
