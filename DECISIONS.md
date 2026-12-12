# Architecture & Design Decisions

## 1. Synchronous SQLAlchemy Sessions
- **Decision:** Use synchronous SQLAlchemy 2.x (`Session`) with `psycopg` (v3) and standard `def` FastAPI path functions for database-backed endpoints.
- **Why:** FastAPI runs synchronous `def` routes in an internal threadpool automatically, so they do not block the event loop. Sync SQLAlchemy avoids `MissingGreenlet` lazy-loading issues and works cleanly with Alembic.
- **Alternatives considered:** Async SQLAlchemy (`AsyncSession` + `asyncpg`).
- **Tradeoff:** Slightly lower theoretical connection concurrency under extreme load, which is acceptable for a portfolio RAG application.

## 2. Dedicated PostgreSQL + pgvector Test Database (`rag_assistant_test`)
- **Decision:** Run backend tests against a dedicated PostgreSQL + `pgvector` database (`rag_assistant_test`) on Docker host port `5435` rather than SQLite.
- **Why:** SQLite does not support `pgvector` (`vector(1536)`), `TSVECTOR` generated columns, `JSONB`, or HNSW/GIN indexes. Testing on real Postgres catches SQL and constraint issues accurately. Port `5435` avoids colliding with native Postgres (`5432`) and other local Docker projects (`5434`).
- **Alternatives considered:** Mocking vector search over SQLite or an in-memory vector store.
- **Tradeoff:** Tests require a running Docker `pgvector` container locally and a Postgres service container in CI.

## 3. Standard JSON Error Envelope
- **Decision:** Return all API errors in one consistent shape: `{"error": {"code": "...", "message": "...", "details": ...}}`.
- **Why:** Callers and the React frontend can rely on one predictable error format, and internal stack traces are never leaked to clients.
- **Alternatives considered:** FastAPI's default `{"detail": ...}` responses.
- **Tradeoff:** Requires custom exception handlers in `app/core/errors.py`.

## 4. Argon2id Password Hashing (`pwdlib`), PyJWT & Refresh Token Flow
- **Decision:** Hash passwords with Argon2id via `pwdlib[argon2]`, issue short-lived HS256 JWT access tokens (`30` min) held in React memory, and pair them with an opaque rotating `httpOnly` `refresh_token` cookie stored as a SHA-256 hash in `refresh_tokens`.
- **Why:** Keeps long-lived credentials inaccessible to JavaScript (XSS protection) while surviving page reloads via `/api/v1/auth/refresh`.
- **Alternatives considered:** Storing JWTs in `localStorage` or skipping refresh tokens.
- **Tradeoff:** Requires a `refresh_tokens` table in PostgreSQL and same-origin API routing in production.

## 5. `users.email` Unique Index and Lowercase Constraint
- **Decision:** Normalize `users.email` to lowercase, enforce `email = lower(email)` with a `CHECK` constraint, and index it uniquely.
- **Why:** Guarantees fast login lookups and prevents duplicate accounts differing only by letter case.
- **Alternatives considered:** PostgreSQL `citext` extension.
- **Tradeoff:** Standard `VARCHAR` + `CHECK` works across all Postgres hosts without extra extensions.

## 6. Embedding Dimension `1536` (`text-embedding-3-small`)
- **Decision:** Configure `chunks.embedding` as `vector(1536)` for OpenAI's `text-embedding-3-small` and store `embedding_model` on each chunk row.
- **Why:** API-based embeddings keep backend RAM usage tiny (important on 512 MB free-tier container hosts like Render) compared to loading a local PyTorch embedding model. Recording `embedding_model` per chunk prevents silently mixing vectors from different models.
- **Alternatives considered:** Local `sentence-transformers` (`384` dims) or Gemini `text-embedding-004` (`768` dims).
- **Tradeoff:** Switching to a model with a different dimension later requires re-embedding existing chunks and an Alembic migration.

## 7. HNSW Vector Index + Generated `tsv` GIN Index on `chunks`
- **Decision:** Create an HNSW index (`vector_cosine_ops`) on `chunks.embedding` and a GIN index on a PostgreSQL generated `tsvector` column (`chunks.tsv`).
- **Why:** HNSW gives fast approximate cosine similarity search without needing an initial training step like IVFFlat, and a `STORED` generated `tsv` column keeps full-text search tokens automatically updated in PostgreSQL for hybrid search (Slice 8).
- **Alternatives considered:** IVFFlat vector index or computing `to_tsvector(...)` on the fly at query time.
- **Tradeoff:** HNSW and `STORED` generated columns use slightly more disk space and insert time, which pays off on every retrieval query.

## 8. Relational & Access-Filter Indexes Across RAG Tables
- **Decision:** Add B-tree indexes on `documents(owner_id)`, `documents(visibility, status)`, `chunks(document_id)`, `conversations(user_id, created_at)`, `messages(conversation_id, created_at)`, and `feedback(message_id)`.
- **Why:**
  - `documents(owner_id)` and `(visibility, status)`: Every retrieval query and document list filters by `status = 'ready'` and `(visibility = 'shared' OR owner_id = current_user.id)`.
  - `chunks(document_id)`: Joining chunks back to `documents` for access filtering and cascading deletes.
  - `conversations(user_id, created_at)` and `messages(conversation_id, created_at)`: Fast user conversation lists and chronological message loading.
  - `feedback(message_id)` + unique `(message_id, user_id)`: Fast feedback lookup while enforcing one rating per user per message.
- **Alternatives considered:** Indexing only primary keys initially.
- **Tradeoff:** Minor write overhead in exchange for fast filtered queries and joins.

## 9. Safe File Uploads & Duplicate Detection (`409 Conflict`)
- **Decision:** Save uploads under server-generated UUID filenames (`uuid4().hex.<ext>`) inside `UPLOAD_DIR`, validate extension + MIME type + file signature/UTF-8 content while streaming up to `MAX_UPLOAD_BYTES` (10 MB), and reject duplicate `(owner_id, file_hash)` uploads with `409 DUPLICATE_DOCUMENT`.
- **Why:** Never trusting client filenames prevents path traversal and file overwrites; streaming with a byte cap stops oversized files from exhausting RAM; skipping duplicates avoids paying twice to embed identical files.
- **Alternatives considered:** Overwriting/replacing an existing document on re-upload, or allowing arbitrary MIME types.
- **Tradeoff:** To re-index a modified file with the same name, a user deletes the old document first or uploads the updated version (which gets a new SHA-256 hash and succeeds).

## 10. Document Parsing (`pypdf`, `python-docx`) & Recursive Chunking
- **Decision:** Parse PDFs with `pypdf` (page by page), DOCX files with `python-docx` (paragraphs + tables), and TXT/MD via UTF-8 reading; split text recursively by paragraph, line, sentence, word, and character using `CHUNK_SIZE_TOKENS` and `CHUNK_OVERLAP_TOKENS` (4 chars/token estimate).
- **Why:** `pypdf` and `python-docx` are pure-Python/lightweight libraries that run reliably in Docker and Windows without native C/Rust PDF bindings. Tracking character spans preserves exact `char_start`/`char_end` offsets and `page_number` for citations, and making chunk size/overlap configurable lets Slice 9–10 evaluations compare settings cleanly.
- **Alternatives considered:** Heavy OCR/layout engines (`unstructured`, `pymupdf`) or adding `tiktoken` just for chunk sizing.
- **Tradeoff:** `pypdf` cannot extract text from image-only scanned PDFs (those fail safely with a clear error message), and 4 chars/token is an approximation rather than an exact BPE token count.

## 11. `Embedder` Protocol (`httpx`) & `BackgroundTasks` Ingestion
- **Decision:** Put embeddings behind an `Embedder` protocol in `app/llm/embeddings.py`, implement `OpenAIEmbedder` directly over `httpx` with bounded retries (max 2), and run ingestion inside FastAPI `BackgroundTasks` using its own independent DB session (`get_session_factory`).
- **Why:** Reusing `httpx` avoids adding another SDK dependency while keeping timeouts, retries, and provider swapping isolated to `app/llm/`. Opening a fresh session in `ingest_document` avoids using a closed request-scoped session after `202 Accepted` returns.
- **Alternatives considered:** Installing the `openai` SDK or setting up a separate Celery/Redis worker queue immediately.
- **Tradeoff:** FastAPI `BackgroundTasks` run inside the API process, so if the server restarts mid-upload an in-flight job is lost (unlike Redis/Celery). That is an explicit Phase 1 tradeoff; moving `ingest_document` to a worker queue later requires changing only how the task is enqueued.

## 12. SQL-Level Access Filtering in Retrieval & `Reranker` Stub
- **Decision:** Enforce document status (`ready`) and visibility (`owner_id = user.id OR visibility = 'shared'`, or all for `admin`) directly inside the PostgreSQL `WHERE` clause before `ORDER BY distance LIMIT top_k`, and define a `Reranker` protocol stub (`NoOpReranker`) for Phase 2.
- **Why:** Post-filtering in Python after `LIMIT top_k` is both a security risk if missed and a recall bug—if another user's private chunks fill the top-k slots, authorized chunks get pushed out and the user receives zero results. Filtering in SQL guarantees both strict isolation and accurate top-k results.
- **Alternatives considered:** Filtering retrieved chunks in Python after running vector search.
- **Tradeoff:** Filtered HNSW queries scan slightly more graph candidates when many documents are private to other users; for multi-tenant enterprise scale, tenant partitioning or iterative pgvector scans (`hnsw.iterative_scan`) can be enabled in Postgres.

## 13. Prompt-in-File, Structured JSON Output & Server-Verified Citations
- **Decision:** Store the RAG system prompt in `app/llm/prompts/rag_answer.md` with a version comment, validate LLM responses against `LLMAnswerPayload` (`{answer, used_sources, can_answer}`), and construct `CitationItem` objects strictly from stored `RetrievedChunk` metadata after filtering `used_sources` to `1..len(chunks)`.
- **Why:** Keeping prompts in Markdown files makes prompt edits easy to review in diffs; Pydantic validation catches malformed JSON (with 1 automatic retry); and building citations from stored Postgres metadata prevents the LLM from hallucinating fake document titles, page numbers, or snippets.
- **Alternatives considered:** Parsing free-form markdown citations from raw LLM text or letting the LLM emit document titles/snippets directly.
- **Tradeoff:** Requires the LLM to return valid JSON, which Groq's `response_format: {"type": "json_object"}` and our 1-retry fallback handle reliably.

## 14. Two-Stage Abstention & Closest-Sources Fallback
- **Decision:** Abstain (`abstained=True, can_answer=False`) in three cases: (1) zero retrieved chunks meet `MIN_RELEVANCE` (short-circuiting before calling the LLM), (2) the LLM returns `can_answer=false`, or (3) the LLM returns `can_answer=true` with zero valid `used_sources` indices. Always attach up to 3 `closest_sources` when abstaining, and return `503 AI_UNAVAILABLE` if the LLM or embedder fails.
- **Why:** Short-circuiting low-relevance queries saves LLM tokens and stops the model from hallucinating on unrelated passages; requiring at least one valid citation prevents uncited guesses; and showing `closest_sources` lets users inspect what documents were checked.
- **Alternatives considered:** Passing every retrieved chunk to the LLM regardless of score, or returning a raw `500` on AI outages.
- **Tradeoff:** If `MIN_RELEVANCE` is tuned too aggressively, legitimate paraphrases might be filtered out; Slice 9–10 evaluations calibrate this threshold using real data.

## 15. Hybrid Search (`vector` + Postgres `tsvector` + Reciprocal Rank Fusion)
- **Decision:** Combine top-N cosine vector hits and top-N PostgreSQL full-text search hits (`plainto_tsquery` + `ts_rank_cd` on `chunks.tsv`) using Reciprocal Rank Fusion (`k=60`), controlled by `RETRIEVAL_MODE=vector|hybrid`. In hybrid mode, a chunk passes the relevance gate if either its vector similarity meets `MIN_RELEVANCE` or it matched `plainto_tsquery` (`keyword_score > 0`).
- **Why:** Vector search captures synonyms and paraphrases, while keyword search catches exact error codes, IDs, and product names (`ERR-5042`). RRF merges two incompatible score scales (`cosine similarity` vs `ts_rank_cd`) using ranks alone (`1 / (60 + rank)`), and preserving `vector_score` / `keyword_score` ensures RRF scores (`~0.03`) aren't wrongly rejected by `MIN_RELEVANCE` (`0.35`).
- **Alternatives considered:** Weighted linear score normalization (`alpha * vec + (1 - alpha) * kw`), or an external BM25 engine like Elasticsearch.
- **Tradeoff:** PostgreSQL `plainto_tsquery` is slightly less tunable than BM25 length parameters, but runs inside the same ACID database and shares the exact same SQL access filter with zero extra infrastructure.

## 16. Follow-Up Query Context & Atomic Conversation Turns
- **Decision:** Pass a bounded window of the last `6` messages (`3` turns) into `LLMClient`, augment retrieval queries for follow-up turns by combining the prior user question with the current question (`_build_retrieval_query`), and commit both the user and assistant `Message` rows only after `answer_question` succeeds.
- **Why:** Combining the previous user question with a short follow-up like *"What about hotels?"* rescues topic context during retrieval with zero extra LLM latency or cost, while committing after `answer_question` guarantees a `503 AI_UNAVAILABLE` error never leaves orphaned unanswered turns.
- **Alternatives considered:** An extra LLM call to rewrite every follow-up query, or saving the user message before calling the LLM.
- **Tradeoff:** Appending the previous user turn works cleanly for direct 1-step follow-ups, whereas radical topic switches inside the same conversation may blend keywords from the prior turn; users can start a fresh conversation for unrelated topics.








## 17. Cross-Origin Refresh Cookies (`SameSite=None; Secure` in Production)
- **Decision:** Keep `REFRESH_COOKIE_SAMESITE` configurable via settings, defaulting to `"lax"` in local HTTP development and `"none"` whenever `effective_cookie_secure` is `True` (when `APP_ENV=production`), enforced by startup validation.
- **Why:** Deploying the frontend on Vercel (`*.vercel.app`) and backend on Render (`*.onrender.com`) puts them on separate sites. Modern browsers withhold `SameSite=Lax` cookies on cross-site `fetch(..., { credentials: "include" })` requests, causing silent refreshes to fail; `SameSite=None; Secure` restores cross-site cookie delivery over HTTPS.
- **Alternatives considered:** Storing refresh tokens in `localStorage`, or proxying API requests through Vercel rewrites.
- **Tradeoff:** Cross-site cookies require explicit `CORS_ORIGINS` (never `*`) and HTTPS in production.

## 18. Per-User & Per-Route In-Process Rate Limiting
- **Decision:** Reuse `SlidingWindowRateLimiter` across `/auth/register` + `/auth/login` (keyed by path + client IP), `/auth/refresh` (separate higher threshold), `/documents` upload (keyed by `user.id`), and `/conversations/{id}/messages` (keyed by `user.id`).
- **Why:** Scoped per-user keys stop one noisy user from exhausting OpenAI/Groq quotas without blocking coworkers on a shared IP, while separating refresh limits stops normal page reloads from tripping login brute-force protection. Reusing the in-process limiter avoids adding a Redis dependency during v1.
- **Alternatives considered:** Adding `slowapi` + Redis immediately, or using one global IP limit.
- **Tradeoff:** In-memory sliding windows reset on container restart and are per-worker process; upgrading to Redis for multi-worker production is planned for Phase 2.

## 19. Non-Root Production `Dockerfile` & Startup Migrations
- **Decision:** Package the backend in a pinned `python:3.12.8-slim-bookworm` container running as a dedicated `appuser`, installing runtime dependencies only (`uv sync --frozen --no-dev`), and running `alembic upgrade head` inside `scripts/start.sh` before `exec uvicorn`.
- **Why:** Dropping `dev` dependencies (`pytest`, `mypy`, `ruff`) reduces image size and attack surface, running non-root follows container least-privilege best practices, and running Alembic on startup ensures schema migrations apply cleanly on managed Postgres hosts (such as Neon) without needing paid release jobs.
- **Alternatives considered:** Running as `root` with all dev dependencies, or running migrations manually via SSH before every deploy.
- **Tradeoff:** Automatic migrations assume single-instance startups or backward-compatible schema changes; multi-replica production deploys should run migrations as a dedicated pre-deploy step.
