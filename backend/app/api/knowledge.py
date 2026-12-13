from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.conversations import enforce_ask_rate_limit
from app.api.deps import get_current_user, get_embedder, get_llm_client, get_reranker
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.llm.base import LLMClient
from app.llm.embeddings import Embedder
from app.models.user import User
from app.schemas.qa import KnowledgeSearchRequest, KnowledgeSearchResponse
from app.services import qa_service
from app.services.reranker_service import Reranker

router = APIRouter(prefix="/knowledge", tags=["knowledge"])


@router.post(
    "/search",
    response_model=KnowledgeSearchResponse,
    dependencies=[Depends(enforce_ask_rate_limit)],
)
def search_shared_knowledge(
    payload: KnowledgeSearchRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    embedder: Annotated[Embedder, Depends(get_embedder)],
    llm_client: Annotated[LLMClient, Depends(get_llm_client)],
    reranker: Annotated[Reranker, Depends(get_reranker)],
) -> KnowledgeSearchResponse:
    """Statelessly search ready shared documents without creating conversation history."""
    return qa_service.search_shared_knowledge(
        db=db,
        query=payload.query,
        current_user=current_user,
        embedder=embedder,
        llm_client=llm_client,
        settings=settings,
        reranker=reranker,
        top_k=payload.top_k,
        include_answer=payload.include_answer,
    )
