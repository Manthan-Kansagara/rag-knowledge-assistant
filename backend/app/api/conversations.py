import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_embedder, get_llm_client, get_reranker
from app.core.config import Settings, get_settings
from app.core.rate_limit import SlidingWindowRateLimiter
from app.db.session import get_db
from app.llm.base import LLMClient
from app.llm.embeddings import Embedder
from app.models.user import User
from app.schemas.common import PaginatedResponse
from app.schemas.conversation import (
    AskQuestionRequest,
    AskQuestionResponse,
    ConversationCreateRequest,
    ConversationDetailResponse,
    ConversationResponse,
    FeedbackRequest,
    FeedbackResponse,
)
from app.services import conversation_service
from app.services.reranker_service import Reranker

router = APIRouter(tags=["conversations"])

_initial_settings = get_settings()
ask_rate_limiter = SlidingWindowRateLimiter(
    max_requests=_initial_settings.ask_rate_limit_max_requests,
    window_seconds=_initial_settings.ask_rate_limit_window_seconds,
    redis_url=_initial_settings.redis_url,
)


def enforce_ask_rate_limit(
    current_user: Annotated[User, Depends(get_current_user)],
) -> None:
    """Rate-limit question answering requests per authenticated user."""
    ask_rate_limiter.check(f"ask:{current_user.id}")


@router.post(
    "/conversations",
    response_model=ConversationResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_conversation(
    payload: ConversationCreateRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> ConversationResponse:
    """Create a new Q&A conversation."""
    conversation = conversation_service.create_conversation(
        db,
        current_user=current_user,
        title=payload.title,
    )
    return ConversationResponse.model_validate(conversation)


@router.get("/conversations", response_model=PaginatedResponse[ConversationResponse])
def list_conversations(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> PaginatedResponse[ConversationResponse]:
    """List the authenticated user's conversations."""
    items, total = conversation_service.list_conversations(
        db,
        current_user=current_user,
        limit=limit,
        offset=offset,
    )
    return PaginatedResponse(
        items=[ConversationResponse.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/conversations/{conversation_id}", response_model=ConversationDetailResponse)
def get_conversation(
    conversation_id: uuid.UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> ConversationDetailResponse:
    """Fetch a conversation and its chronological messages."""
    conversation, messages = conversation_service.get_conversation_detail(
        db,
        conversation_id=conversation_id,
        current_user=current_user,
    )
    base = ConversationResponse.model_validate(conversation)
    return ConversationDetailResponse(
        **base.model_dump(),
        messages=messages,
    )


@router.post(
    "/conversations/{conversation_id}/messages",
    response_model=AskQuestionResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(enforce_ask_rate_limit)],
)
def ask_question(
    conversation_id: uuid.UUID,
    payload: AskQuestionRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    embedder: Annotated[Embedder, Depends(get_embedder)],
    llm_client: Annotated[LLMClient, Depends(get_llm_client)],
    reranker: Annotated[Reranker, Depends(get_reranker)],
) -> AskQuestionResponse:
    """Ask a question inside a conversation and receive a grounded cited answer."""
    convo, user_msg, assistant_msg = conversation_service.ask_in_conversation(
        db,
        conversation_id=conversation_id,
        current_user=current_user,
        question=payload.question,
        embedder=embedder,
        llm_client=llm_client,
        settings=settings,
        reranker=reranker,
    )
    return AskQuestionResponse(
        conversation=convo,
        user_message=user_msg,
        assistant_message=assistant_msg,
    )


@router.post("/messages/{message_id}/feedback", response_model=FeedbackResponse)
def submit_feedback(
    message_id: uuid.UUID,
    payload: FeedbackRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> FeedbackResponse:
    """Submit or update thumbs up/down feedback on an assistant message."""
    feedback = conversation_service.submit_feedback(
        db,
        message_id=message_id,
        current_user=current_user,
        payload=payload,
    )
    return FeedbackResponse.model_validate(feedback)
