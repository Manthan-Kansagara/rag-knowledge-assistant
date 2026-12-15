# RAG Knowledge Assistant

[![CI](https://github.com/Manthan-Kansagara/rag-knowledge-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/Manthan-Kansagara/rag-knowledge-assistant/actions/workflows/ci.yml)

A multi-user Retrieval-Augmented Generation (RAG) web application where users upload documents, ask questions answered strictly from accessible sources with verified citations, and measure retrieval quality with a repeatable evaluation suite. Built with FastAPI, PostgreSQL (`pgvector`), React, TypeScript, OpenAI embeddings, and Groq chat models. When accessible documents do not contain the answer, the assistant abstains honestly instead of guessing.

**Live Demo:** https://rag-knowledge-assistant-rose.vercel.app

*(Note: The backend runs on Render's free tier, so the first request after ~15 minutes of inactivity may take 30–60 seconds while the container wakes up. Phase 2 upgrades—Redis ingestion queue, FlashRank reranker, and Langfuse tracing—live on the `phase2` branch and are deployed together in the unified [AI Ops Copilot](https://github.com/Manthan-Kansagara/ai-ops-copilot) platform.)*

---

## Features

- **Authentication & Role-Based Document Access:** Email + password login with Argon2id hashing (`pwdlib`), short-lived HS256 JWT access tokens held in React memory, and rotating `httpOnly` refresh cookies. Documents are `private` (owner only) or `shared` (all signed-in users), with `admin` moderation visibility—enforced inside PostgreSQL retrieval `WHERE` filters.
- **Asynchronous Document Ingestion:** Upload PDF, DOCX, TXT, or MD files up to `10 MB` (`202 Accepted` + background ingestion with status polling for `processing`, `ready`, and `failed`), SHA-256 duplicate detection (`409`), text cleaning, configurable recursive chunking, and batched OpenAI embeddings (`1536` dims).
- **Vector & Hybrid Search (`RRF`):** Supports pure `pgvector` HNSW cosine similarity (`vector` mode) and hybrid retrieval combining cosine similarity + PostgreSQL full-text search (`tsvector` + GIN index) via Reciprocal Rank Fusion (`k=60`, `hybrid` mode).
- **Grounded Answers, Citations & Two-Stage Abstention:** System prompt stored in `backend/app/llm/prompts/rag_answer.md` treats `<context>` and `<question>` as untrusted data. Outputs are Pydantic-validated, citations `[1]`, `[2]` are reconstructed strictly from stored chunk metadata, and low-relevance or unanswerable queries abstain with up to 3 closest sources.
- **Multi-Turn Conversations & Feedback:** Follow-up questions carry a bounded 6-message history window and blend prior turn context for retrieval, with atomic message persistence and thumbs up/down feedback.
- **Internal Evaluation Benchmark:** Internal 45-question benchmark (`eval/dataset.jsonl`) across 5 sample docs (`eval/docs/`) measuring `Hit Rate @5`, `MRR`, and abstention accuracy in [docs/EVAL_RESULTS.md](docs/EVAL_RESULTS.md).
- **Hardening & Production Packaging:** Per-IP auth rate limits, per-user upload & Q&A rate limits, request body size caps (`413`), security headers (`HSTS`, `X-Frame-Options`, `nosniff`), non-root `backend/Dockerfile`, and full GitHub Actions CI.

---

## Tech Stack

| Layer | Technology |
|---|---|
| Frontend | React 19, Vite, TypeScript (`strict`), React Router, TanStack Query, Tailwind CSS v4 |
| Backend | Python 3.12+, FastAPI, Pydantic v2, SQLAlchemy 2.x, Alembic, `httpx`, `pypdf`, `python-docx` |
| Database | PostgreSQL 16 + `pgvector` (`HNSW` vector index + `GIN` `tsvector` index) |
| Auth & Security | Argon2id (`pwdlib`), HS256 JWT (`PyJWT`), rotating `httpOnly` refresh cookies, in-process rate limiting |
| AI Providers | OpenAI `text-embedding-3-small` (`1536` dims) + Groq `openai/gpt-oss-20b` behind `Embedder` / `LLMClient` protocols |
| Testing & Quality | `pytest` + `TestClient`, Vitest + React Testing Library, `ruff`, `mypy`, `eslint`, `prettier`, `tsc` |
| CI & Deployment | GitHub Actions (`backend`, `frontend`, `docker`), Neon (Postgres), Render (backend Docker), Vercel (frontend) |

---

## Architecture Overview

```mermaid
flowchart LR
  User["Browser (React + Vite + Tailwind)"] -->|"HTTPS + JWT + Refresh Cookie"| API["FastAPI Backend"]
  API -->|"BackgroundTasks Ingestion"| Ingest["Parse -> Chunk -> Embed"]
  Ingest -->|"Batch Embeddings"| OpenAI["OpenAI Embeddings API"]
  Ingest -->|"Store Chunks + Vector + tsv"| PG["PostgreSQL 16 + pgvector"]
  API -->|"Hybrid RRF Search (SQL Access Filter)"| PG
  API -->|"Grounded JSON Prompt (<context>)"| Groq["Groq Chat Completions API"]
```

Detailed diagrams (request flow, ER model, and folder guide) live in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

---

## Evaluation Summary (Internal 45-Question Benchmark)

Real measured runs of `eval/run_eval.py` against the internal `eval/docs/` corpus (5 docs, 45 questions: 35 answerable + 10 unanswerable) using OpenAI `text-embedding-3-small` and Groq `openai/gpt-oss-20b`. Because chunking and search were tuned on this internal question set, treat these numbers as internal regression benchmarks rather than general out-of-domain accuracy:

| Mode | Chunk Size (tokens) | Overlap | Chunks | LLM Gate | Hit Rate @5 | MRR | Abstention Accuracy |
|---|---:|---:|---:|---|---:|---:|---:|
| `vector` | 600 | 80 | 5 | Retrieval threshold (`0.35`) | 0.7143 | 0.7143 | 0.7111 |
| `hybrid` | 600 | 80 | 5 | Retrieval threshold (`0.35`) | 0.7429 | 0.7429 | 0.7333 |
| `vector` | 150 | 25 | 20 | Retrieval threshold (`0.35`) | 1.0000 | 1.0000 | 0.8889 |
| `hybrid` | 150 | 25 | 20 | Retrieval + Groq `can_answer` | **1.0000** | **1.0000** | **0.9778** (`34/35` answered, `10/10` abstained) |

Full table and real `q13` failure analysis: [docs/EVAL_RESULTS.md](docs/EVAL_RESULTS.md).

---

## Demo Accounts (Fake Seed Data)

Run `python -m scripts.seed` to populate these local/demo accounts:

| Role | Email | Password | Permissions |
|---|---|---|---|
| Standard User | `priya@example.com` | `UserDemoPassword123!` | Own private docs + all shared docs |
| Second User | `sam@example.com` | `UserDemoPassword123!` | Own private docs + all shared docs |
| Admin | `admin@example.com` | `AdminDemoPassword123!` | All private and shared docs |

---

## Run Locally (Windows PowerShell)

*(macOS/Linux users can run the same commands in bash using `export` instead of `$env:`.)*

### 1. Prerequisites
- Docker Desktop (for local PostgreSQL 16 + `pgvector` on port `5435`)
- Python 3.12+ and [`uv`](https://docs.astral.sh/uv/)
- Node.js 20+ and `npm`
- Groq API key (`LLM_API_KEY`) and OpenAI API key (`EMBEDDING_API_KEY`)

### 2. Configure Environment & Start Database
```powershell
Copy-Item .env.example .env
# Edit .env and add your LLM_API_KEY (Groq) and EMBEDDING_API_KEY (OpenAI).

docker compose up -d --wait
```

### 3. Start the Backend (`http://127.0.0.1:8000`)
```powershell
cd backend
uv sync
uv run alembic upgrade head
uv run python -m scripts.seed
uv run uvicorn app.main:app --reload --port 8000
```

### 4. Start the Frontend (`http://localhost:5173`)
In a second PowerShell terminal:
```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173` in your browser (Swagger API docs are at `http://127.0.0.1:8000/docs`).

---

## Environment Variables

| Variable | Default / Example | Required | Purpose |
|---|---|---|---|
| `APP_ENV` | `development` (`production` in deploy) | Yes | Enables HSTS and secure cookie defaults in production |
| `DEBUG` | `true` (`false` in production) | Yes | Must be `false` when `APP_ENV=production` |
| `DATABASE_URL` | `postgresql+psycopg://postgres:postgres@localhost:5435/rag_assistant` | Yes | Main PostgreSQL + `pgvector` URL |
| `TEST_DATABASE_URL` | `postgresql+psycopg://postgres:postgres@localhost:5435/rag_assistant_test` | Tests | Separate Postgres database for `pytest` |
| `JWT_SECRET` | 32+ char random string | Yes | HS256 JWT signing secret |
| `LLM_PROVIDER` / `LLM_MODEL` / `LLM_BASE_URL` | `groq` / `openai/gpt-oss-20b` / `https://api.groq.com/openai/v1` | Yes | OpenAI-compatible chat provider |
| `LLM_API_KEY` | *(secret)* | Live QA | Groq API key |
| `EMBEDDING_PROVIDER` / `EMBEDDING_MODEL` / `EMBEDDING_DIMENSION` | `openai` / `text-embedding-3-small` / `1536` | Yes | Embedding model (`1536` matches DB `vector(1536)`) |
| `EMBEDDING_BASE_URL` / `EMBEDDING_API_KEY` | `https://api.openai.com/v1` / *(secret)* | Live Ingest/QA | OpenAI API endpoint and key |
| `CHUNK_SIZE_TOKENS` / `CHUNK_OVERLAP_TOKENS` | `600` / `80` (use `150`/`25` or `300`/`50` for tighter chunks) | No | Recursive chunk sizing |
| `RETRIEVAL_MODE` | `vector` (use `hybrid` for best accuracy) | No | Selects `vector` or `hybrid` (vector + FTS + RRF) |
| `TOP_N` / `TOP_K` / `MIN_RELEVANCE` | `20` / `5` / `0.35` | No | Candidate pool, prompt limit, and vector threshold |
| `AUTH_RATE_LIMIT_*` / `ASK_RATE_LIMIT_*` / `UPLOAD_RATE_LIMIT_*` | `10`/`60`, `20`/`60`, `10`/`60` | No | In-process sliding-window limits |
| `REFRESH_COOKIE_SAMESITE` | Unset (`lax` HTTP / `none` HTTPS) | No | Allows cross-site Vercel -> Render refresh cookies |
| `CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Yes | Allowed frontend origins (explicit URLs in production) |
| `VITE_API_BASE_URL` | *(empty locally; Render URL on Vercel)* | Frontend Prod | Baked into Vite bundle at build time |

---

## Running Tests & Quality Checks

### Backend (automated tests mock LLM & embeddings — zero API cost)
```powershell
docker compose up -d --wait
cd backend
uv run ruff check . ../eval/run_eval.py
uv run ruff format --check . ../eval/run_eval.py
uv run mypy app
uv run pytest -v
```
*(Optional live API smoke tests marked `@pytest.mark.live` are skipped unless `RUN_LIVE_AI_TESTS=true`.)*

### Frontend
```powershell
cd frontend
npm run lint
npm run format:check
npm run typecheck
npm test
npm run build
```

---

## API Overview (`/api/v1`)

Interactive OpenAPI docs are available at `/docs`.

| Endpoint | Method | Purpose |
|---|---|---|
| `/api/v1/health` | `GET` | Health + DB connectivity check |
| `/api/v1/auth/register`, `/login`, `/refresh`, `/logout`, `/me` | `POST` / `GET` | Account auth, rotating refresh cookie, profile |
| `/api/v1/documents` | `POST` / `GET` | Upload doc (`202`), list accessible docs |
| `/api/v1/documents/{id}` | `GET` / `PATCH` / `DELETE` | Inspect status, toggle `private`/`shared`, delete file + chunks |
| `/api/v1/conversations` | `POST` / `GET` | Create or list user's chat threads |
| `/api/v1/conversations/{id}` | `GET` | Fetch thread and message history |
| `/api/v1/conversations/{id}/messages` | `POST` | Ask question -> cited answer or honest abstention |
| `/api/v1/messages/{id}/feedback` | `POST` | Submit/update `up`/`down` feedback |

---

## Design Decisions & Tradeoffs

See [DECISIONS.md](DECISIONS.md) for detailed explanations of:
- Sync SQLAlchemy + real Postgres/pgvector test database vs SQLite mocks
- In-memory JWT + rotating `httpOnly` `SameSite=None; Secure` cookie vs `localStorage`
- HNSW vector index + stored `tsvector` GIN index + RRF hybrid retrieval
- Server-enforced SQL access filtering and server-built citations
- Two-stage abstention and bounding prompt injection inside `<context>` delimiters

---

## Known Limitations

- **Scanned / image-only PDFs:** `pypdf` extracts text layers only (no OCR), so scanned image PDFs fail ingestion safely with a clear error message.
- **In-process background ingestion & rate limiting:** Uploads ingest via FastAPI `BackgroundTasks` and rate limits live in memory per worker process.
- **Free-tier hosting limits:** Render's free instance sleeps after idle inactivity (30–60s cold start) and uses ephemeral container storage for `/app/uploads` (parsed chunks and embeddings persist in Neon PostgreSQL).
- **Fact lookup focus:** Retrieval injects top `TOP_K` chunks per turn, so broad "summarize this entire 200-page file" prompts are outside v1 scope.

---

## What I Would Improve Next

1. Move `ingest_document` and rate limiting to **Redis + a background worker** (`RQ` or `Celery`) for multi-worker reliability.
2. Implement the **cross-encoder reranker** behind our existing `Reranker` protocol (`backend/app/services/reranker_service.py`) to improve multi-document ranking.
3. Store original uploaded files in **S3 / Cloudflare R2** instead of container disk, and add optional **OCR** fallback for scanned PDFs.
4. Add lightweight **LLM observability** (latency/cost tracking dashboards) and streaming token responses for long answers.
