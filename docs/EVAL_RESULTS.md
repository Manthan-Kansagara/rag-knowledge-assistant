# Evaluation Results (Internal 45-Question Benchmark)

All metrics below were produced by running `eval/run_eval.py` against PostgreSQL 16 + `pgvector` (`rag_assistant_test`) over the 5 fictional company documents in `eval/docs/` and the internal 45-question benchmark in `eval/dataset.jsonl` (`35` answerable including exact error/policy codes, `10` unanswerable). Because retrieval parameters were tuned on this internal set, these figures measure internal corpus regression quality rather than general out-of-domain accuracy.

- **Date:** 2026-12-12 (UTC)
- **Commit:** `54c57da`
- **Embedding model:** OpenAI `text-embedding-3-small` (`1536` dimensions)
- **Chat LLM (live end-to-end run):** Groq `openai/gpt-oss-20b`
- **Retrieval settings:** `TOP_N=20`, `TOP_K=5`, `MIN_RELEVANCE=0.35`, `RRF_K=60`

---

## Comparison Table

| Mode | Chunk Size (tokens) | Overlap (tokens) | Total Chunks | LLM Gate | Hit Rate @5 | Raw Hit Rate @5 | MRR | Abstention Accuracy | Answerable Non-Abstain | Unanswerable Abstain |
|---|---:|---:|---:|---|---:|---:|---:|---:|---:|---:|
| `vector` | 600 | 80 | 5 | Retrieval threshold only | 0.7143 | 1.0000 | 0.7143 | 0.7111 | 0.7143 (25/35) | 0.7000 (7/10) |
| `hybrid` | 600 | 80 | 5 | Retrieval threshold only | 0.7429 | 1.0000 | 0.7429 | 0.7333 | 0.7429 (26/35) | 0.7000 (7/10) |
| `vector` | 150 | 25 | 20 | Retrieval threshold only | 1.0000 | 1.0000 | 1.0000 | 0.8889 | 1.0000 (35/35) | 0.5000 (5/10) |
| `hybrid` | 150 | 25 | 20 | Retrieval threshold only | 1.0000 | 1.0000 | 1.0000 | 0.8889 | 1.0000 (35/35) | 0.5000 (5/10) |
| `hybrid` | 150 | 25 | 20 | Retrieval + Groq `can_answer` | **1.0000** | **1.0000** | **1.0000** | **0.9778** | 0.9714 (34/35) | **1.0000** (10/10) |

### Key Takeaways
1. **Smaller section-sized chunks (`150` tokens vs `600` tokens) had the largest impact on retrieval:** At `600` tokens, entire multi-section documents fit into single chunks, diluting cosine similarity for targeted questions (`0.23–0.33`). Splitting into `150`-token chunks pushed `Hit Rate @5` and `MRR` from `0.7143` (`vector`) / `0.7429` (`hybrid`) to **`1.0000`**. *(Note: For longer multi-page PDFs with verbose prose, `300–600` tokens remains configurable via `CHUNK_SIZE_TOKENS`.)*
2. **`hybrid` outperformed `vector` at `600` tokens:** Rescued `q32` (*HTTP 429 rate-limit headers*, vector similarity `0.3261 < 0.35`) via exact full-text matching, raising `Hit Rate @5` from `0.7143` to `0.7429`.
3. **Why two-stage abstention matters:** At `chunk_size=150`, retrieval-only `unanswerable_abstain` dropped to `0.5000` because questions like *"What is the annual base salary of the CEO at Northstar Cloud?"* (`q36`, cosine similarity `0.4865`) shared company/role vocabulary with real chunks. Enabling the Groq `can_answer=false` gate raised `unanswerable_abstain` to **`1.0000` (10/10)** and overall `Abstention Accuracy` to **`0.9778`** (`0` LLM errors).

---

## Real Failure Case Analysis

- **Question (`q13`):** `"What does error code ERR-5042 mean and how do you fix it?"` (`answerable: true`, expected doc: `incident_runbook.md`)
- **What happened in baseline (`vector`, `chunk_size=600`):**
  - `incident_runbook.md` ranked #1 in raw vector distance (`raw_hit_rate_at_k = 1.0000`), **but** its cosine similarity was only **`0.2424`** — below `MIN_RELEVANCE=0.35`, so the assistant falsely abstained (`abstained=True`).
  - Even in `hybrid` mode at `chunk_size=600`, `keyword_score` was `None` because PostgreSQL's `plainto_tsquery('english', ...)` joins all non-stopword tokens with `AND` (`error & code & err-5042 & mean & fix`), and `incident_runbook.md` uses the word *"remediation"* instead of *"fix"* and does not contain *"mean"*.
- **Root cause:**
  1. A 600-token chunk mixed SEV-1/2/3 SLAs, four distinct error codes (`ERR-5042`, `ERR-4108`, `ERR-9001`, `ERR-3317`), and database failover steps into one embedding vector, diluting the semantic signal of the 2-sentence `ERR-5042` entry.
  2. Strict `AND` keyword matching rejected the natural phrasing *"how do you fix it?"*.
- **Fix & measured improvement:**
  - Lowering `chunk_size_tokens` from `600` to `150` (with `25`-token overlap) isolated each runbook section into focused chunks (`5` -> `20` chunks total). `q13` and all 9 other diluted questions jumped above `MIN_RELEVANCE=0.35`, raising `Hit Rate @5` to **`1.0000`** and `MRR` to **`1.0000`**, while the live Groq `can_answer` gate preserved **`100%` abstention on all 10 unanswerable questions**.
