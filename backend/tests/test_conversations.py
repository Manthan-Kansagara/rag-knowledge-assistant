import uuid

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.document import DocumentVisibility
from app.models.user import User
from app.schemas.qa import LLMAnswerPayload
from tests.conftest import FakeEmbedder, FakeLLMClient
from tests.test_retrieval import _seed_doc_with_chunk


def test_conversations_require_authentication(client: TestClient) -> None:
    convo_id = uuid.uuid4()
    msg_id = uuid.uuid4()
    assert client.post("/api/v1/conversations", json={}).status_code == 401
    assert client.get("/api/v1/conversations").status_code == 401
    assert client.get(f"/api/v1/conversations/{convo_id}").status_code == 401
    assert (
        client.post(
            f"/api/v1/conversations/{convo_id}/messages", json={"question": "hi"}
        ).status_code
        == 401
    )
    assert (
        client.post(f"/api/v1/messages/{msg_id}/feedback", json={"rating": "up"}).status_code == 401
    )


def test_create_list_ask_followup_and_feedback_happy_path(
    client: TestClient,
    db_session: Session,
    regular_user: User,
    user_auth_headers: dict[str, str],
    fake_embedder: FakeEmbedder,
    fake_llm_client: FakeLLMClient,
) -> None:
    question_1 = "What is the daily meal allowance?"
    vec_1 = fake_embedder.embed_texts([question_1])[0]
    _seed_doc_with_chunk(
        db_session,
        owner=regular_user,
        title="Travel Policy",
        content="Daily meal allowance is $65 per day and hotels are capped at $220 per night.",
        embedding=vec_1,
        visibility=DocumentVisibility.PRIVATE,
    )

    # Create a conversation without an explicit title -> auto-titled on first question.
    create_resp = client.post("/api/v1/conversations", headers=user_auth_headers, json={})
    assert create_resp.status_code == 201
    convo_id = create_resp.json()["id"]
    assert create_resp.json()["title"] == "New conversation"

    fake_embedder.calls.clear()
    fake_llm_client.canned_payload = LLMAnswerPayload(
        answer="The daily meal allowance is $65 per day [1].",
        used_sources=[1],
        can_answer=True,
    )
    ask_1 = client.post(
        f"/api/v1/conversations/{convo_id}/messages",
        headers=user_auth_headers,
        json={"question": question_1},
    )
    assert ask_1.status_code == 201
    body_1 = ask_1.json()
    assert body_1["conversation"]["title"] == question_1
    assert body_1["user_message"]["role"] == "user"
    assistant_1 = body_1["assistant_message"]
    assert assistant_1["role"] == "assistant"
    assert assistant_1["abstained"] is False
    assert len(assistant_1["citations"]) == 1
    assert assistant_1["citations"][0]["document_title"] == "Travel Policy"

    # Ask follow-up question -> retrieval query combines prior user question + follow-up,
    # and LLM receives prior turn in message history.
    question_2 = "What about hotels?"
    combined_query = f"{question_1}\n{question_2}"
    vec_2 = fake_embedder.embed_texts([combined_query])[0]
    _seed_doc_with_chunk(
        db_session,
        owner=regular_user,
        title="Hotel Cap Addendum",
        content="Standard hotel cap is $220 per night.",
        embedding=vec_2,
    )
    fake_embedder.calls.clear()
    fake_llm_client.calls.clear()
    fake_llm_client.canned_payload = LLMAnswerPayload(
        answer="Hotels are capped at $220 per night [1].",
        used_sources=[1],
        can_answer=True,
    )
    ask_2 = client.post(
        f"/api/v1/conversations/{convo_id}/messages",
        headers=user_auth_headers,
        json={"question": question_2},
    )
    assert ask_2.status_code == 201
    assert fake_embedder.calls == [[combined_query]]
    sent_messages = fake_llm_client.calls[0]["messages"]
    assert isinstance(sent_messages, list)
    # 2 prior messages + 1 current prompt message = 3 messages
    assert len(sent_messages) == 3

    # Submit feedback -> up, then update cleanly to down with a comment.
    msg_id = assistant_1["id"]
    fb_up = client.post(
        f"/api/v1/messages/{msg_id}/feedback",
        headers=user_auth_headers,
        json={"rating": "up"},
    )
    assert fb_up.status_code == 200
    assert fb_up.json()["rating"] == "up"

    fb_down = client.post(
        f"/api/v1/messages/{msg_id}/feedback",
        headers=user_auth_headers,
        json={"rating": "down", "comment": "Wanted the high-cost city cap too."},
    )
    assert fb_down.status_code == 200
    assert fb_down.json()["rating"] == "down"
    assert fb_down.json()["comment"] == "Wanted the high-cost city cap too."

    # Rating a user message returns 400.
    user_msg_id = body_1["user_message"]["id"]
    bad_fb = client.post(
        f"/api/v1/messages/{user_msg_id}/feedback",
        headers=user_auth_headers,
        json={"rating": "up"},
    )
    assert bad_fb.status_code == 400
    assert bad_fb.json()["error"]["code"] == "INVALID_FEEDBACK_TARGET"

    # Detail endpoint returns ordered messages and persisted user_feedback.
    detail = client.get(f"/api/v1/conversations/{convo_id}", headers=user_auth_headers)
    assert detail.status_code == 200
    msgs = detail.json()["messages"]
    assert [m["role"] for m in msgs] == ["user", "assistant", "user", "assistant"]
    assert msgs[1]["user_feedback"] == "down"

    listed = client.get("/api/v1/conversations?limit=10&offset=0", headers=user_auth_headers)
    assert listed.status_code == 200
    assert listed.json()["total"] == 1


def test_conversation_ownership_isolation_and_not_found(
    client: TestClient,
    db_session: Session,
    regular_user: User,
    user_auth_headers: dict[str, str],
    second_user_auth_headers: dict[str, str],
    fake_embedder: FakeEmbedder,
) -> None:
    create_resp = client.post(
        "/api/v1/conversations",
        headers=user_auth_headers,
        json={"title": "Private Thread"},
    )
    convo_id = create_resp.json()["id"]

    # Second user cannot see it in list, read detail, or post messages.
    other_list = client.get("/api/v1/conversations", headers=second_user_auth_headers).json()
    assert other_list["total"] == 0
    assert (
        client.get(
            f"/api/v1/conversations/{convo_id}", headers=second_user_auth_headers
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/conversations/{convo_id}/messages",
            headers=second_user_auth_headers,
            json={"question": "Snooping?"},
        ).status_code
        == 403
    )

    ask_resp = client.post(
        f"/api/v1/conversations/{convo_id}/messages",
        headers=user_auth_headers,
        json={"question": "Unanswerable without docs"},
    )
    assert ask_resp.status_code == 201
    msg_id = ask_resp.json()["assistant_message"]["id"]

    assert (
        client.post(
            f"/api/v1/messages/{msg_id}/feedback",
            headers=second_user_auth_headers,
            json={"rating": "down"},
        ).status_code
        == 403
    )

    missing_id = uuid.uuid4()
    assert (
        client.get(f"/api/v1/conversations/{missing_id}", headers=user_auth_headers).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/messages/{missing_id}/feedback",
            headers=user_auth_headers,
            json={"rating": "up"},
        ).status_code
        == 404
    )


def test_conversation_history_window_abstention_persistence_and_ai_outage(
    client: TestClient,
    db_session: Session,
    regular_user: User,
    user_auth_headers: dict[str, str],
    fake_embedder: FakeEmbedder,
    fake_llm_client: FakeLLMClient,
    test_settings: Settings,
) -> None:
    convo_id = client.post("/api/v1/conversations", headers=user_auth_headers, json={}).json()["id"]

    # Seed 4 turns (8 messages) so we verify history window caps at 6 messages.
    for turn in range(4):
        q = f"Turn {turn} question"
        prev_q = f"Turn {turn - 1} question"
        ret_q = f"{prev_q}\n{q}" if turn > 0 else q
        vec = fake_embedder.embed_texts([ret_q])[0]
        _seed_doc_with_chunk(
            db_session,
            owner=regular_user,
            title=f"Doc {turn}",
            content=f"Answer for turn {turn}.",
            embedding=vec,
        )
        fake_llm_client.canned_payload = LLMAnswerPayload(
            answer=f"Answer {turn} [1].",
            used_sources=[1],
            can_answer=True,
        )
        assert (
            client.post(
                f"/api/v1/conversations/{convo_id}/messages",
                headers=user_auth_headers,
                json={"question": q},
            ).status_code
            == 201
        )

    # Turn 5: LLM receives at most 6 prior messages + 1 current message = 7 messages.
    fake_llm_client.calls.clear()
    q5 = "Turn 4 question"
    ret_q5 = f"Turn 3 question\n{q5}"
    _seed_doc_with_chunk(
        db_session,
        owner=regular_user,
        title="Doc 4",
        content="Answer for turn 4.",
        embedding=fake_embedder.embed_texts([ret_q5])[0],
    )
    assert (
        client.post(
            f"/api/v1/conversations/{convo_id}/messages",
            headers=user_auth_headers,
            json={"question": q5},
        ).status_code
        == 201
    )
    assert len(fake_llm_client.calls[0]["messages"]) == 7  # type: ignore[arg-type]

    # AI outage returns 503 and does NOT leave an orphan user message in the conversation.
    before_count = len(
        client.get(f"/api/v1/conversations/{convo_id}", headers=user_auth_headers).json()[
            "messages"
        ]
    )
    fake_llm_client.fail_with = "Groq unavailable"
    outage_resp = client.post(
        f"/api/v1/conversations/{convo_id}/messages",
        headers=user_auth_headers,
        json={"question": q5},
    )
    assert outage_resp.status_code == 503
    assert outage_resp.json()["error"]["code"] == "AI_UNAVAILABLE"

    after_count = len(
        client.get(f"/api/v1/conversations/{convo_id}", headers=user_auth_headers).json()[
            "messages"
        ]
    )
    assert after_count == before_count
