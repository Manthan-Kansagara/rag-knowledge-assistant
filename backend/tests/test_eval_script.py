import sys
from pathlib import Path

from app.core.config import Settings
from tests.conftest import TEST_DATABASE_URL, FakeEmbedder

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from eval.run_eval import (  # noqa: E402
    DEFAULT_DATASET_PATH,
    DEFAULT_DOCS_DIR,
    CachingEmbedder,
    load_dataset,
    run_evaluation,
)


def test_eval_dataset_meets_spec_counts_and_references_real_docs() -> None:
    questions = load_dataset(DEFAULT_DATASET_PATH)
    assert 40 <= len(questions) <= 60

    answerable = [q for q in questions if q.answerable]
    unanswerable = [q for q in questions if not q.answerable]
    assert len(answerable) >= 30
    assert len(unanswerable) >= 10

    available_docs = {p.name for p in DEFAULT_DOCS_DIR.iterdir() if p.is_file()}
    assert len(available_docs) >= 4
    for item in answerable:
        assert item.expected_doc in available_docs
    for item in unanswerable:
        assert item.expected_doc is None


def test_run_evaluation_with_fake_embedder_and_cache(tmp_path: Path) -> None:
    cache_file = tmp_path / "eval_cache.json"
    fake_embedder = FakeEmbedder()
    cached = CachingEmbedder(fake_embedder, cache_path=cache_file)
    settings = Settings(
        app_env="test",
        debug=False,
        database_url=TEST_DATABASE_URL,
        retrieval_mode="hybrid",
        chunk_size_tokens=200,
        chunk_overlap_tokens=30,
        top_k=5,
        top_n=10,
        min_relevance=0.35,
    )

    first = run_evaluation(
        database_url=TEST_DATABASE_URL,
        settings=settings,
        embedder=cached,
    )
    assert first.total_questions == 45
    assert 0.0 <= first.hit_rate_at_k <= 1.0
    assert 0.0 <= first.mrr <= 1.0
    assert 0.0 <= first.abstention_accuracy <= 1.0
    assert first.embedder_api_calls > 0

    calls_after_first = cached.api_calls
    second = run_evaluation(
        database_url=TEST_DATABASE_URL,
        settings=settings,
        embedder=cached,
    )
    assert second.embedder_api_calls == calls_after_first
