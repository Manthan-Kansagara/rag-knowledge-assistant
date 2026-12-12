# System Architecture

## 1. High-Level Component Diagram

```mermaid
flowchart TB
  subgraph Client["Frontend (Vercel / React + Vite + TS)"]
    UI["Pages: Login, Register, Documents, Chat"]
    TQ["TanStack Query + In-Memory JWT Client"]
    UI --> TQ
  end

  subgraph API["Backend (Render Docker / FastAPI)"]
    MW["Middleware: CORS, Security Headers, Body Size Cap, Request ID"]
    Routers["Routers (/api/v1: auth, documents, conversations, health)"]
    Services["Services: auth, document, ingestion, retrieval, qa, conversation"]
    LLM["app/llm: Embedder & LLMClient (httpx + bounded retries)"]
    Prompt["app/llm/prompts/rag_answer.md"]
    Disk["UPLOAD_DIR (UUID-named files)"]

    MW --> Routers --> Services
    Services --> LLM
    Services --> Prompt
    Services --> Disk
  end

  subgraph Data["PostgreSQL 16 + pgvector (Neon / Docker)"]
    Users["users & refresh_tokens"]
    Docs["documents & chunks (vector(1536) HNSW + tsv GIN)"]
    Chats["conversations, messages & feedback"]
  end

  subgraph External["External AI APIs"]
    OAI["OpenAI Embeddings API (text-embedding-3-small)"]
    Groq["Groq Chat Completions API (openai/gpt-oss-20b)"]
  end

  TQ -->|"HTTPS JSON + httpOnly Refresh Cookie"| MW
  Services --> Users
  Services --> Docs
  Services --> Chats
  LLM -->|"Embed Batches / Query Vector"| OAI
  LLM -->|"Structured JSON Q&A"| Groq
```

---

## 2. Core Request Flows

### A. Document Upload & Background Ingestion
```mermaid
sequenceDiagram
  autonumber
  actor User
  participant FE as React DocumentsPage
  participant API as FastAPI /documents
  participant Disk as UPLOAD_DIR
  participant DB as PostgreSQL + pgvector
  participant OAI as OpenAI Embeddings

  User->>FE: Selects PDF/DOCX/TXT/MD + clicks Upload
  FE->>API: POST /api/v1/documents (JWT + multipart file)
  API->>API: Check per-user rate limit & validate ext/MIME/magic bytes/SHA-256
  API->>Disk: Write <uuid>.<ext>
  API->>DB: Insert documents row (status="processing")
  API-->>FE: 202 Accepted (document metadata)
  loop Every 2s while status == "processing"
    FE->>API: GET /api/v1/documents
    API-->>FE: Document list (processing -> ready/failed)
  end
  Note over API,OAI: FastAPI BackgroundTasks (fresh DB session)
  API->>Disk: Read saved file & extract text/pages
  API->>API: Recursive chunking (CHUNK_SIZE_TOKENS, overlap)
  API->>OAI: Embed chunks in batches (EMBEDDING_BATCH_SIZE=64)
  OAI-->>API: 1536-dim vectors
  API->>DB: Insert chunks rows + update status="ready" (or "failed")
```

### B. Grounded Question Answering & Abstention
```mermaid
sequenceDiagram
  autonumber
  actor User
  participant FE as React ChatPage
  participant API as FastAPI /conversations/{id}/messages
  participant DB as PostgreSQL + pgvector
  participant OAI as OpenAI Embeddings
  participant Groq as Groq Chat LLM

  User->>FE: Submits question
  FE->>API: POST /api/v1/conversations/{id}/messages
  API->>API: Check per-user ask_rate_limiter & conversation ownership
  API->>OAI: Embed question (+ prior user turn for follow-ups)
  OAI-->>API: Query vector
  API->>DB: SQL WHERE ready & (owner_id == user OR shared OR admin)
  Note over API,DB: Hybrid mode merges vector top-N + GIN tsv top-N via RRF (k=60)
  DB-->>API: Ranked top-K chunks + scores
  alt No chunk passes MIN_RELEVANCE / keyword gate
    API->>DB: Commit user msg + abstained assistant msg (closest_sources)
    API-->>FE: 201 Created (abstained=true, closest_sources)
  else Relevant chunks found
    API->>Groq: System prompt (<context> untrusted data) + 6-msg history + question
    Groq-->>API: JSON {answer, used_sources, can_answer}
    API->>API: Verify used_sources against sent chunks & attach DB metadata
    API->>DB: Commit user & assistant messages atomically
    API-->>FE: 201 Created (answer + verified citations, or abstained=true)
  end
```

---

## 3. Database Schema (ER Diagram)

```mermaid
erDiagram
  USERS ||--o{ REFRESH_TOKENS : "has sessions"
  USERS ||--o{ DOCUMENTS : "owns"
  DOCUMENTS ||--o{ CHUNKS : "split into"
  USERS ||--o{ CONVERSATIONS : "starts"
  CONVERSATIONS ||--o{ MESSAGES : "contains"
  MESSAGES ||--o{ FEEDBACK : "receives"
  USERS ||--o{ FEEDBACK : "submits"

  USERS {
    uuid id PK
    string email UK "lowercase CHECK"
    string full_name
    string password_hash "Argon2id"
    string role "user | admin"
    boolean is_active
    timestamptz created_at
    timestamptz updated_at
  }

  REFRESH_TOKENS {
    uuid id PK
    uuid user_id FK
    string token_hash UK "SHA-256"
    timestamptz expires_at
    timestamptz revoked_at
  }

  DOCUMENTS {
    uuid id PK
    uuid owner_id FK
    string title
    string original_filename
    string stored_filename UK "UUID on disk"
    string file_type "pdf | docx | txt | md"
    int file_size
    string file_hash "SHA-256"
    string status "processing | ready | failed"
    string visibility "private | shared"
    int page_count
  }

  CHUNKS {
    uuid id PK
    uuid document_id FK
    int chunk_index
    text content
    int page_number
    int char_start
    int char_end
    vector_1536 embedding "HNSW index"
    string embedding_model
    tsvector tsv "GENERATED GIN index"
    int token_estimate
  }

  CONVERSATIONS {
    uuid id PK
    uuid user_id FK
    string title
  }

  MESSAGES {
    uuid id PK
    uuid conversation_id FK
    string role "user | assistant"
    text content
    jsonb citations
    boolean abstained
    int latency_ms
    jsonb retrieval_debug
  }

  FEEDBACK {
    uuid id PK
    uuid message_id FK
    uuid user_id FK "UNIQUE(message_id, user_id)"
    string rating "up | down"
    text comment
  }
```

---

## 4. Repository & Folder Guide

| Path | Responsibility |
|---|---|
| `backend/app/main.py` | FastAPI app factory, middleware stack, exception handlers, router registration |
| `backend/app/core/` | Settings (`Pydantic BaseSettings`), Argon2/JWT helpers, logging middleware, error envelope, rate limiter, security headers |
| `backend/app/db/` | SQLAlchemy base declarative class with UUID/timestamps and database session helper |
| `backend/app/models/` | ORM table definitions for users, refresh tokens, documents, chunks (`vector(1536)` + `tsvector`), conversations, messages, feedback |
| `backend/app/schemas/` | Pydantic v2 request/response DTOs and structured LLM schema (`LLMAnswerPayload`) |
| `backend/app/api/` | HTTP routers (`auth`, `documents`, `conversations`, `health`) and `Depends` guards (`get_current_user`, `require_admin`, rate limiters) |
| `backend/app/services/` | Business logic separated from HTTP: auth, storage, parsing, recursive chunking, ingestion, vector/hybrid retrieval, QA & abstention, conversation turns |
| `backend/app/llm/` | `LLMClient` / `Embedder` protocols, `httpx` clients with bounded retries, and `prompts/rag_answer.md` |
| `backend/migrations/` | Alembic schema migrations (`0001_initial_schema.py` enables `pgvector` and creates all tables/indexes) |
| `backend/scripts/` | `seed.py` (idempotent demo users) and `start.sh` (runs migrations + starts Uvicorn in Docker) |
| `backend/tests/` | `pytest` integration & unit suites using real `rag_assistant_test` Postgres + deterministic `FakeEmbedder` / `FakeLLMClient` |
| `eval/` | Fictional benchmark docs (`eval/docs/`), 45-question dataset (`dataset.jsonl`), and `run_eval.py` |
| `frontend/src/api/` | Typed fetch wrapper (`client.ts` with in-flight 401 refresh deduplication) and endpoint helpers |
| `frontend/src/hooks/` | Auth context (`AuthProvider`), theme toggle, and TanStack Query hooks (including conditional 2s polling) |
| `frontend/src/components/` | Navigation layout, protected routes, expandable citation chips, toast alerts, loading/empty/error states |
| `frontend/src/pages/` | Login, Register, Documents management, Chat + citations UI, and 404 page |
| `frontend/src/tests/` | Vitest + React Testing Library suites for auth, document upload/visibility/delete, and chat/citations/feedback |
| `docs/` | `ARCHITECTURE.md` and `EVAL_RESULTS.md` |
| `.github/workflows/` | GitHub Actions CI running backend, frontend, and production Docker build checks |
