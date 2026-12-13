"""Repeatable evaluation runner for the RAG Knowledge Assistant retrieval and QA pipeline."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
import uuid
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import create_engine, delete, text
from sqlalchemy.orm import Session, sessionmaker

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import app.models  # noqa: E402, F401
from app.core.config import Settings  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.llm.base import LLMClient, LLMUnavailableError  # noqa: E402
from app.llm.embeddings import Embedder, OpenAIEmbedder  # noqa: E402
from app.llm.provider import OpenAICompatibleLLMClient  # noqa: E402
from app.models.chunk import Chunk  # noqa: E402
from app.models.document import Document, DocumentStatus, DocumentVisibility  # noqa: E402
from app.models.user import User, UserRole  # noqa: E402
from app.services.chunker_service import chunk_document  # noqa: E402
from app.services.parser_service import parse_document  # noqa: E402
from app.services.qa_service import generate_grounded_answer  # noqa: E402
from app.services.reranker_service import (  # noqa: E402
    NoOpReranker,
    Reranker,
    build_reranker,
)
from app.services.retrieval_service import (  # noqa: E402
    RetrievedChunk,
    retrieve_chunks_with_candidates,
)

EVAL_DIR = REPO_ROOT / "eval"
DEFAULT_DOCS_DIR = EVAL_DIR / "docs"
DEFAULT_DATASET_PATH = EVAL_DIR / "dataset.jsonl"


@dataclass(frozen=True)
class EvalQuestion:
    id: str
    question: str
    expected_doc: str | None
    expected_page_or_chunk_hint: str | None
    reference_answer: str
    answerable: bool


@dataclass(frozen=True)
class QuestionResult:
    id: str
    question: str
    answerable: bool
    expected_doc: str | None
    abstained: bool
    hit_at_k: bool | None
    reciprocal_rank: float | None
    top_doc: str | None
    top_score: float | None
    top_vector_score: float | None
    top_keyword_score: float | None
    answer_preview: str | None = None


@dataclass(frozen=True)
class EvalSummary:
    timestamp_utc: str
    commit_hash: str
    retrieval_mode: str
    reranker_enabled: bool
    chunk_size_tokens: int
    chunk_overlap_tokens: int
    chunk_count: int
    top_k: int
    top_n: int
    min_relevance: float
    total_questions: int
    answerable_count: int
    unanswerable_count: int
    hit_rate_at_k: float
    raw_hit_rate_at_k: float
    mrr: float
    abstention_accuracy: float
    answerable_non_abstain_rate: float
    unanswerable_abstain_rate: float
    embedder_api_calls: int
    llm_errors: int
    failures: list[QuestionResult]


class CachingEmbedder:
    """Wrap an Embedder with a local JSON cache to avoid duplicate API calls across runs."""

    def __init__(self, inner: Embedder, cache_path: Path | None = None) -> None:
        self._inner = inner
        self._cache_path = cache_path
        self._cache: dict[str, list[float]] = {}
        self.api_calls = 0
        if cache_path is not None and cache_path.exists():
            loaded = json.loads(cache_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                self._cache = {str(k): [float(x) for x in v] for k, v in loaded.items()}

    @property
    def model_name(self) -> str:
        return self._inner.model_name

    @property
    def dimension(self) -> int:
        return self._inner.dimension

    def _key(self, text_value: str) -> str:
        return hashlib.sha256(f"{self.model_name}\n{text_value}".encode()).hexdigest()

    def embed_texts(self, texts: list[str], *, timeout_s: float = 30.0) -> list[list[float]]:
        missing_texts: list[str] = []
        missing_keys: list[str] = []
        keys = [self._key(t) for t in texts]

        for text_val, key in zip(texts, keys, strict=True):
            if key not in self._cache and key not in missing_keys:
                missing_texts.append(text_val)
                missing_keys.append(key)

        if missing_texts:
            self.api_calls += 1
            new_vectors = self._inner.embed_texts(missing_texts, timeout_s=timeout_s)
            for key, vec in zip(missing_keys, new_vectors, strict=True):
                self._cache[key] = vec
            if self._cache_path is not None:
                self._cache_path.parent.mkdir(parents=True, exist_ok=True)
                self._cache_path.write_text(json.dumps(self._cache), encoding="utf-8")

        return [self._cache[key] for key in keys]


def load_dataset(dataset_path: Path = DEFAULT_DATASET_PATH) -> list[EvalQuestion]:
    questions: list[EvalQuestion] = []
    for line in dataset_path.read_text(encoding="utf-8").splitlines():
        cleaned = line.strip()
        if not cleaned:
            continue
        raw = json.loads(cleaned)
        questions.append(
            EvalQuestion(
                id=str(raw["id"]),
                question=str(raw["question"]),
                expected_doc=str(raw["expected_doc"]) if raw.get("expected_doc") else None,
                expected_page_or_chunk_hint=(
                    str(raw["expected_page_or_chunk_hint"])
                    if raw.get("expected_page_or_chunk_hint")
                    else None
                ),
                reference_answer=str(raw["reference_answer"]),
                answerable=bool(raw["answerable"]),
            )
        )
    return questions


def _current_git_hash() -> str:
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(REPO_ROOT),
            stderr=subprocess.DEVNULL,
            text=True,
        )
        return out.strip()
    except Exception:
        return "unknown"


def _ingest_eval_docs(
    db: Session,
    *,
    owner: User,
    docs_dir: Path,
    embedder: Embedder,
    settings: Settings,
) -> int:
    total_chunks = 0
    for file_path in sorted(docs_dir.iterdir()):
        if not file_path.is_file():
            continue
        ext = file_path.suffix.lower().lstrip(".")
        parsed = parse_document(file_path, ext)
        chunks = chunk_document(
            parsed,
            chunk_size_tokens=settings.chunk_size_tokens,
            chunk_overlap_tokens=settings.chunk_overlap_tokens,
        )
        raw_bytes = file_path.read_bytes()
        doc = Document(
            owner_id=owner.id,
            title=file_path.name,
            original_filename=file_path.name,
            stored_filename=f"eval-{uuid.uuid4().hex}.{ext}",
            file_type=ext,
            file_size=len(raw_bytes),
            file_hash=hashlib.sha256(raw_bytes).hexdigest(),
            status=DocumentStatus.READY.value,
            visibility=DocumentVisibility.PRIVATE.value,
            page_count=parsed.page_count,
        )
        db.add(doc)
        db.flush()

        vectors = embedder.embed_texts(
            [c.content for c in chunks],
            timeout_s=settings.embedding_timeout_seconds,
        )
        for item, vector in zip(chunks, vectors, strict=True):
            db.add(
                Chunk(
                    document_id=doc.id,
                    chunk_index=item.chunk_index,
                    content=item.content,
                    page_number=item.page_number,
                    char_start=item.char_start,
                    char_end=item.char_end,
                    embedding=vector,
                    embedding_model=embedder.model_name,
                    token_estimate=item.token_estimate,
                )
            )
        total_chunks += len(chunks)
    db.commit()
    return total_chunks


def _first_matching_rank(chunks: list[RetrievedChunk], expected_doc: str | None) -> int | None:
    if expected_doc is None:
        return None
    for idx, chunk in enumerate(chunks, start=1):
        if chunk.document_title == expected_doc:
            return idx
    return None


def run_evaluation(
    *,
    database_url: str,
    settings: Settings,
    embedder: Embedder,
    docs_dir: Path = DEFAULT_DOCS_DIR,
    dataset_path: Path = DEFAULT_DATASET_PATH,
    llm_client: LLMClient | None = None,
    llm_delay_s: float = 0.0,
    reranker: Reranker | None = None,
) -> EvalSummary:
    """Ingest eval docs into an isolated test user, evaluate all questions, and clean up."""
    questions = load_dataset(dataset_path)
    engine = create_engine(database_url, pool_pre_ping=True)
    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.create_all(bind=engine)
    session_local = sessionmaker(bind=engine, autocommit=False, autoflush=False)

    eval_email = f"eval-{uuid.uuid4().hex[:10]}@example.com"
    results: list[QuestionResult] = []
    raw_hits = 0
    llm_errors = 0

    with session_local() as db:
        eval_user = User(
            email=eval_email,
            full_name="Evaluation Runner",
            password_hash=hash_password("EvalRunnerPass123!"),
            role=UserRole.USER.value,
            is_active=True,
        )
        db.add(eval_user)
        db.commit()
        db.refresh(eval_user)

        try:
            chunk_count = _ingest_eval_docs(
                db,
                owner=eval_user,
                docs_dir=docs_dir,
                embedder=embedder,
                settings=settings,
            )

            # Batch-embed all questions once up front to minimize API round-trips.
            embedder.embed_texts(
                [q.question for q in questions],
                timeout_s=settings.embedding_timeout_seconds,
            )

            active_reranker = reranker if reranker is not None else build_reranker(settings)
            for item in questions:
                outcome = retrieve_chunks_with_candidates(
                    db,
                    query=item.question,
                    current_user=eval_user,
                    embedder=embedder,
                    settings=settings,
                    reranker=active_reranker,
                )
                abstained = len(outcome.relevant_chunks) == 0
                answer_preview: str | None = None
                if llm_client is not None and not abstained:
                    try:
                        qa_res = generate_grounded_answer(
                            question=item.question,
                            chunks=outcome.relevant_chunks,
                            closest_chunks=outcome.closest_chunks,
                            llm_client=llm_client,
                            settings=settings,
                        )
                        abstained = qa_res.abstained
                        answer_preview = qa_res.answer[:140]
                    except LLMUnavailableError:
                        llm_errors += 1
                        answer_preview = "[LLM_UNAVAILABLE]"
                    if llm_delay_s > 0:
                        time.sleep(llm_delay_s)

                top = outcome.closest_chunks[0] if outcome.closest_chunks else None
                if item.answerable:
                    rel_rank = _first_matching_rank(outcome.relevant_chunks, item.expected_doc)
                    raw_rank = _first_matching_rank(outcome.closest_chunks, item.expected_doc)
                    if raw_rank is not None:
                        raw_hits += 1
                    hit = rel_rank is not None
                    rr = (1.0 / rel_rank) if rel_rank is not None else 0.0
                else:
                    hit = None
                    rr = None

                results.append(
                    QuestionResult(
                        id=item.id,
                        question=item.question,
                        answerable=item.answerable,
                        expected_doc=item.expected_doc,
                        abstained=abstained,
                        hit_at_k=hit,
                        reciprocal_rank=rr,
                        top_doc=top.document_title if top else None,
                        top_score=round(top.score, 4) if top else None,
                        top_vector_score=(
                            round(top.vector_score, 4)
                            if top and top.vector_score is not None
                            else None
                        ),
                        top_keyword_score=(
                            round(top.keyword_score, 4)
                            if top and top.keyword_score is not None
                            else None
                        ),
                        answer_preview=answer_preview,
                    )
                )
        finally:
            db.rollback()
            db.execute(delete(User).where(User.id == eval_user.id))
            db.commit()
            engine.dispose()

    answerable_results = [r for r in results if r.answerable]
    unanswerable_results = [r for r in results if not r.answerable]

    hit_rate = (
        sum(1 for r in answerable_results if r.hit_at_k) / len(answerable_results)
        if answerable_results
        else 0.0
    )
    raw_hit_rate = raw_hits / len(answerable_results) if answerable_results else 0.0
    mrr = (
        sum(r.reciprocal_rank or 0.0 for r in answerable_results) / len(answerable_results)
        if answerable_results
        else 0.0
    )
    correct_abstentions = sum(
        1
        for r in results
        if (r.abstained and not r.answerable) or (not r.abstained and r.answerable)
    )
    abstention_acc = correct_abstentions / len(results) if results else 0.0
    ans_non_abstain = (
        sum(1 for r in answerable_results if not r.abstained) / len(answerable_results)
        if answerable_results
        else 0.0
    )
    unans_abstain = (
        sum(1 for r in unanswerable_results if r.abstained) / len(unanswerable_results)
        if unanswerable_results
        else 0.0
    )

    failures = [
        r
        for r in results
        if (r.answerable and not r.hit_at_k) or (not r.answerable and not r.abstained)
    ]

    api_calls = embedder.api_calls if isinstance(embedder, CachingEmbedder) else 0
    return EvalSummary(
        timestamp_utc=datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
        commit_hash=_current_git_hash(),
        retrieval_mode=settings.retrieval_mode,
        reranker_enabled=not isinstance(active_reranker, NoOpReranker),
        chunk_size_tokens=settings.chunk_size_tokens,
        chunk_overlap_tokens=settings.chunk_overlap_tokens,
        chunk_count=chunk_count,
        top_k=settings.top_k,
        top_n=settings.top_n,
        min_relevance=settings.min_relevance,
        total_questions=len(results),
        answerable_count=len(answerable_results),
        unanswerable_count=len(unanswerable_results),
        hit_rate_at_k=round(hit_rate, 4),
        raw_hit_rate_at_k=round(raw_hit_rate, 4),
        mrr=round(mrr, 4),
        abstention_accuracy=round(abstention_acc, 4),
        answerable_non_abstain_rate=round(ans_non_abstain, 4),
        unanswerable_abstain_rate=round(unans_abstain, 4),
        embedder_api_calls=api_calls,
        llm_errors=llm_errors,
        failures=failures,
    )


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run RAG retrieval/QA evaluation suite.")
    parser.add_argument("--mode", choices=["vector", "hybrid"], default=None)
    parser.add_argument("--chunk-size", type=int, default=None)
    parser.add_argument("--chunk-overlap", type=int, default=None)
    parser.add_argument("--top-k", type=int, default=None)
    parser.add_argument("--top-n", type=int, default=None)
    parser.add_argument("--min-relevance", type=float, default=None)
    parser.add_argument(
        "--cache-file",
        type=Path,
        default=REPO_ROOT / ".local" / "eval_embeddings_cache.json",
    )
    parser.add_argument("--live-llm", action="store_true")
    parser.add_argument("--rerank", action="store_true")
    parser.add_argument("--llm-delay", type=float, default=0.0)
    parser.add_argument("--json-out", type=Path, default=None)
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    base_settings = Settings()
    updates: dict[str, object] = {}
    if args.mode is not None:
        updates["retrieval_mode"] = args.mode
    if args.chunk_size is not None:
        updates["chunk_size_tokens"] = args.chunk_size
    if args.chunk_overlap is not None:
        updates["chunk_overlap_tokens"] = args.chunk_overlap
    if args.top_k is not None:
        updates["top_k"] = args.top_k
    if args.top_n is not None:
        updates["top_n"] = args.top_n
    if args.min_relevance is not None:
        updates["min_relevance"] = args.min_relevance
    if args.rerank:
        updates["reranker_enabled"] = True

    settings = base_settings.model_copy(update=updates)
    test_db_url = os.getenv(
        "TEST_DATABASE_URL",
        "postgresql+psycopg://postgres:postgres@localhost:5435/rag_assistant_test",
    )

    raw_embedder = OpenAIEmbedder(
        base_url=settings.embedding_base_url,
        api_key=settings.embedding_api_key,
        model=settings.embedding_model,
        dimension=settings.embedding_dimension,
    )
    embedder = CachingEmbedder(raw_embedder, cache_path=args.cache_file)
    llm_client = (
        OpenAICompatibleLLMClient(
            base_url=settings.llm_base_url,
            api_key=settings.llm_api_key,
            model=settings.llm_model,
        )
        if args.live_llm
        else None
    )

    summary = run_evaluation(
        database_url=test_db_url,
        settings=settings,
        embedder=embedder,
        llm_client=llm_client,
        llm_delay_s=args.llm_delay,
    )

    print(
        f"Eval [{summary.retrieval_mode} rerank={summary.reranker_enabled}] "
        f"chunk_size={summary.chunk_size_tokens} "
        f"overlap={summary.chunk_overlap_tokens} chunks={summary.chunk_count} "
        f"top_k={summary.top_k} min_rel={summary.min_relevance} commit={summary.commit_hash}"
    )
    print(
        f"  Questions: {summary.total_questions} "
        f"(answerable={summary.answerable_count}, unanswerable={summary.unanswerable_count})"
    )
    print(
        f"  Hit Rate @{summary.top_k}: {summary.hit_rate_at_k:.4f} "
        f"(raw={summary.raw_hit_rate_at_k:.4f})"
    )
    print(f"  MRR: {summary.mrr:.4f}")
    print(
        f"  Abstention Accuracy: {summary.abstention_accuracy:.4f} "
        f"(ans_ok={summary.answerable_non_abstain_rate:.4f}, "
        f"unans_ok={summary.unanswerable_abstain_rate:.4f})"
    )
    print(f"  OpenAI Embedding API calls (uncached batches): {summary.embedder_api_calls}")
    if args.live_llm:
        print(f"  Live LLM errors: {summary.llm_errors}")
    if summary.failures:
        print("  Failures:")
        for fail in summary.failures:
            print(
                f"    - {fail.id} (answerable={fail.answerable}, expected={fail.expected_doc}, "
                f"abstained={fail.abstained}, top={fail.top_doc} score={fail.top_score} "
                f"vec={fail.top_vector_score} kw={fail.top_keyword_score}): {fail.question}"
            )

    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(asdict(summary), indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
