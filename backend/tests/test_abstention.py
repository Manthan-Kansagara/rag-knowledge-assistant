import pytest
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError
from app.models.document import DocumentVisibility
from app.models.user import User
from app.schemas.qa import LLMAnswerPayload
from app.services.qa_service import ABSTAIN_MESSAGE, answer_question, generate_grounded_answer
from tests.conftest import FakeEmbedder, FakeLLMClient
from tests.test_retrieval import _seed_doc_with_chunk, _unit_vec


class _FixedQueryEmbedder(FakeEmbedder):
    def __init__(self, fixed_vector: list[float], *, fail_with: str | None = None) -> None:
        super().__init__(fail_with=fail_with)
        self._fixed_vector = fixed_vector

    def embed_texts(self, texts: list[str], *, timeout_s: float = 30.0) -> list[list[float]]:
        self.calls.append(list(texts))
        if self.fail_with is not None:
            from app.llm.embeddings import EmbedderError

            raise EmbedderError(self.fail_with)
        return [self._fixed_vector for _ in texts]


def test_answer_question_happy_path_returns_citations_and_no_abstention(
    db_session: Session,
    regular_user: User,
    test_settings: Settings,
) -> None:
    vec = _unit_vec(1.0, 0.0)
    _seed_doc_with_chunk(
        db_session,
        owner=regular_user,
        title="Travel Policy",
        content="Meal allowance is up to $60 per day during business travel.",
        embedding=vec,
    )
    embedder = _FixedQueryEmbedder(vec)
    llm = FakeLLMClient(
        canned_payload=LLMAnswerPayload(
            answer="The daily meal allowance during business travel is $60 [1].",
            used_sources=[1],
            can_answer=True,
        )
    )

    result = answer_question(
        db=db_session,
        question="What is the daily meal allowance?",
        current_user=regular_user,
        embedder=embedder,
        llm_client=llm,
        settings=test_settings,
    )

    assert result.abstained is False
    assert result.can_answer is True
    assert "$60" in result.answer
    assert len(result.citations) == 1
    assert result.citations[0].document_title == "Travel Policy"
    assert result.closest_sources == []


def test_abstains_without_llm_call_when_below_min_relevance_and_returns_closest_sources(
    db_session: Session,
    regular_user: User,
    test_settings: Settings,
) -> None:
    _seed_doc_with_chunk(
        db_session,
        owner=regular_user,
        title="Office Wifi Guide",
        content="Guest Wi-Fi password rotates every Monday morning.",
        embedding=_unit_vec(0.0, 1.0),
    )
    # Orthogonal query vector gives cosine similarity 0.0 (< default min_relevance 0.35).
    embedder = _FixedQueryEmbedder(_unit_vec(1.0, 0.0))
    llm = FakeLLMClient()

    result = answer_question(
        db=db_session,
        question="What is the CEO salary?",
        current_user=regular_user,
        embedder=embedder,
        llm_client=llm,
        settings=test_settings,
    )

    assert result.abstained is True
    assert result.can_answer is False
    assert result.answer == ABSTAIN_MESSAGE
    assert result.citations == []
    assert len(result.closest_sources) == 1
    assert result.closest_sources[0].document_title == "Office Wifi Guide"
    assert llm.calls == []


def test_abstains_when_user_has_no_accessible_documents(
    db_session: Session,
    regular_user: User,
    second_user: User,
    test_settings: Settings,
) -> None:
    vec = _unit_vec(1.0, 0.0)
    _seed_doc_with_chunk(
        db_session,
        owner=regular_user,
        title="Private Roadmap",
        content="Internal roadmap notes.",
        embedding=vec,
        visibility=DocumentVisibility.PRIVATE,
    )
    embedder = _FixedQueryEmbedder(vec)
    llm = FakeLLMClient()

    result = answer_question(
        db=db_session,
        question="What is on the roadmap?",
        current_user=second_user,
        embedder=embedder,
        llm_client=llm,
        settings=test_settings,
    )

    assert result.abstained is True
    assert result.citations == []
    assert result.closest_sources == []
    assert llm.calls == []


def test_abstains_when_model_returns_can_answer_false_or_no_valid_citations(
    db_session: Session,
    regular_user: User,
    test_settings: Settings,
) -> None:
    vec = _unit_vec(1.0, 0.0)
    _seed_doc_with_chunk(
        db_session,
        owner=regular_user,
        title="Onboarding Checklist",
        content="New hires receive a laptop on day one.",
        embedding=vec,
    )
    embedder = _FixedQueryEmbedder(vec)

    model_abstain_llm = FakeLLMClient(
        canned_payload=LLMAnswerPayload(
            answer="The documents do not mention parking permits.",
            used_sources=[],
            can_answer=False,
        )
    )
    abstained = answer_question(
        db=db_session,
        question="Where do I get a parking permit?",
        current_user=regular_user,
        embedder=embedder,
        llm_client=model_abstain_llm,
        settings=test_settings,
    )
    assert abstained.abstained is True
    assert abstained.can_answer is False
    assert abstained.citations == []
    assert len(abstained.closest_sources) == 1
    assert "parking" in abstained.answer.lower()

    # If the model claims can_answer=True but supplies only invalid citation indices, still abstain.
    uncited_llm = FakeLLMClient(
        canned_payload=LLMAnswerPayload(
            answer="Ungrounded guess [99].",
            used_sources=[99],
            can_answer=True,
        )
    )
    from app.services.retrieval_service import retrieve_chunks_with_candidates

    outcome = retrieve_chunks_with_candidates(
        db_session,
        query="laptop",
        current_user=regular_user,
        embedder=embedder,
        settings=test_settings,
    )
    guarded = generate_grounded_answer(
        question="laptop",
        chunks=outcome.relevant_chunks,
        closest_chunks=outcome.closest_chunks,
        llm_client=uncited_llm,
        settings=test_settings,
    )
    assert guarded.abstained is True
    assert guarded.can_answer is False
    assert guarded.answer == ABSTAIN_MESSAGE
    assert len(guarded.closest_sources) == 1


def test_ai_unavailable_raises_clean_503_app_error_on_llm_or_embedder_failure(
    db_session: Session,
    regular_user: User,
    test_settings: Settings,
) -> None:
    vec = _unit_vec(1.0, 0.0)
    _seed_doc_with_chunk(
        db_session,
        owner=regular_user,
        title="IT Policy",
        content="Reset passwords every 90 days.",
        embedding=vec,
    )

    failing_embedder = _FixedQueryEmbedder(vec, fail_with="Embedding timeout")
    with pytest.raises(AppError) as embed_exc:
        answer_question(
            db=db_session,
            question="Password policy?",
            current_user=regular_user,
            embedder=failing_embedder,
            llm_client=FakeLLMClient(),
            settings=test_settings,
        )
    assert embed_exc.value.status_code == 503
    assert embed_exc.value.code == "AI_UNAVAILABLE"

    failing_llm = FakeLLMClient(fail_with="Groq 503")
    with pytest.raises(AppError) as llm_exc:
        answer_question(
            db=db_session,
            question="Password policy?",
            current_user=regular_user,
            embedder=_FixedQueryEmbedder(vec),
            llm_client=failing_llm,
            settings=test_settings,
        )
    assert llm_exc.value.status_code == 503
    assert llm_exc.value.code == "AI_UNAVAILABLE"
