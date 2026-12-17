# DataLens AI — Final Implementation Notes

Concise engineering summary for reviewers covering architecture, security guarantees, verification metrics, and documented trade-offs.

---

## 1. Project Overview
**DataLens AI** is a production-oriented, agentic data analytics platform where users upload one or more CSV datasets, inspect inferred schemas and data quality, query datasets in natural language, generate interactive Plotly charts, investigate deduplicated statistical anomalies, produce automatic KPI dashboards and forecasts, and export compiled analytical reports (PDF, Markdown, HTML, CSV).

Every numerical metric, table cell, chart axis, and report table originates from validated backend computation (`DuckDB`, `Pandas`, `NumPy`, `Scikit-learn`) rather than unconstrained LLM generation.

---

## 2. Technology Stack
- **Frontend:** React 19, TypeScript (strict), Vite, Tailwind CSS, shadcn/ui-styled primitives, TanStack React Query, Lucide React, lazy-loaded `plotly.js-dist-min`, `react-markdown` + `remark-gfm`, Sonner; Vitest + Testing Library (`Node.js 24 LTS`).
- **Backend:** Python 3.12 (`3.12.10`), FastAPI, Pydantic v2, pydantic-settings, DuckDB `2.0.1`, SQLGlot `30.40.0`, Pandas `3.1.2`, NumPy `2.5.5`, Scikit-learn `1.10.0`, LangGraph `1.3.3`, ReportLab `5.1.3`, Matplotlib `3.11.2`, SQLite (`WAL`, schema `v4`).
- **AI Providers:** Unified `LLMProvider` abstraction supporting Google Gemini (`google-genai`), OpenAI (`openai`), local Ollama (`httpx` REST), and an explicit opt-in deterministic `MockLLMProvider`.
- **Deployment & CI:** Multi-stage Dockerfiles (`python:3.12-slim` + `node:24-alpine`), unprivileged Nginx reverse proxy (`nginxinc/nginx-unprivileged:1.28-alpine`), Docker Compose, and GitHub Actions CI.

---

## 3. Agentic Architecture
Natural-language questions execute inside a bounded 10-stage LangGraph `StateGraph` (`agents/graph.py`, `agents/nodes.py`):
1. Question understanding, intent classification, and recent session context loading.
2. Session-scoped dataset and schema selection.
3. Structured `AnalyticalPlan` Pydantic validation (including generalized business metric resolution via `MetricResolver` and clarification prompts on ambiguous/metric-free schemas).
4. Deterministic tool routing across an allowlisted 10-tool registry (`tools/registry.py`).
5. Schema-aware DuckDB SQL drafting (with unconfirmed `many_to_many` join guards) and AST-derived display-only Pandas code generation.
6. SQLGlot validation, query caching, and locked DuckDB execution with bounded retry loops (`MAX_SQL_RETRIES = 2`).
7. Result shape verification (empty/truncated checks).
8. Interactive Plotly chart specification building (`bar`, `line`, `pie`, `scatter`, `histogram`, `box`) against returned result columns only.
9. Grounded narrative generation (`verify_narrative_grounding`) plus structured `AnalyticalEvidence` (`methodology`, `datasets_used`, `columns_used`, `filters_applied`, `calculations`, `assumptions`, `limitations`).
10. Persistence of conversation history and `analysis_runs` telemetry into SQLite.

---

## 4. Secure SQL Execution & Zero Arbitrary Python Execution
- **No Arbitrary Python Execution:** `eval`, `exec`, subprocesses, and Python REPL tools never exist. Equivalent Pandas snippets (`services/pandas_generator.py`) are **display-only reproducibility references** translated from validated SQL ASTs.
- **SQLGlot AST Allowlist (`services/sql_validator.py`):** Enforces single statements (`SELECT` / `UNION`), whitelisted AST nodes and functions, recursive lexical CTE/subquery table scoping to the active session, anti-Cartesian join checks (`CROSS` / `NATURAL` / implicit comma / tautological `ON 1=1`), `WITH RECURSIVE` blocking, complexity bounds (`MAX_AST_NODES=300`, `MAX_AST_DEPTH=18`, `MAX_JOINS=5`), and automatic `LIMIT` capping (`<= 1000`).
- **Two-Phase Locked DuckDB (`services/duckdb_engine.py`):** Loads only active session datasets into an ephemeral `:memory:` DuckDB connection, then issues `enable_external_access=false`, extension loading disabled, bounded `memory_limit` (`512MB`) and `threads` (`2`), `lock_configuration=true`, and a `threading.Timer` calling `con.interrupt()` on timeout (`504 QUERY_TIMEOUT`).

---

## 5. Deterministic Analytical Grounding
`services/grounding.py` computes exact column summaries (`compute_verified_table_summary`) and audits generated LLM prose against returned rows:
- Checks literal figure presence, entity-to-value associations, ranking order, scale/unit mismatches (`~1000x`), missing negative signs, unsupported percentages, and global extrema assertions on truncated tables.
- Resolves comparative superlatives (`highest`, `lowest`, `peak`, `trough`, `top N`, `largest increase/decline`, `second highest/lowest`) across unsorted rows and natural-language month aliases (`January 2025` <-> `2025-01`).
- Replaces invalid or swapped comparative summaries automatically with a deterministic chronological or evidence-backed summary while flagging any mismatch cleanly.

---

## 6. Independent Evaluation Methodology
`eval/run_eval.py` and `eval/ground_truth.py` contain **zero `app` imports** and calculate expected CSV answers independently via Python stdlib across **16 benchmarks** in 4 categories:
- `assignment` (`EX-01`–`EX-06`, including negative cumulative profit underperformance `EX-03`, exact follow-up SQL retrieval `EX-05`, and injected outlier recall `EX-06`).
- `analytical` (non-retail `clinic_services` generalization, confirmed category joins, ambiguous metric clarification, adversarial grounding verification).
- `security` (CSV prompt injection, SQLGlot AST attack rejection, cross-session and missing-token isolation).
- `infrastructure` (data quality diagnostics, automatic dashboard totals + cache hit/invalidation, PDF/CSV/Markdown/HTML exports).

---

## 7. Session Isolation
- Each workspace receives a server-generated `sess_<32-hex>` identifier plus a secret `sec_<48-hex>` token stored server-side as a SHA-256 `token_hash` and compared via `secrets.compare_digest` (`REQUIRE_SESSION_TOKEN=true` by default).
- Dataset uploads and report exports are path-confined under `upload_dir/<session_id>/`. Cross-session requests return `403`, missing/invalid tokens return `401`, and `APP_ENV=production` rejects startup if `REQUIRE_SESSION_TOKEN=false`, `LLM_ALLOW_MOCK_PROVIDER=true`, `LLM_PROVIDER=mock`, or wildcard `CORS_ORIGINS` are configured.

---

## 8. Anomaly Detection, Forecasting & Query Caching
- **Anomaly Detection (`services/anomaly_detector.py`):** Combines IQR fences, MAD Modified Z-Score (handling zero MAD safely), and deterministic `IsolationForest(random_state=42)` while deduplicating findings by exact `(dataset_id, row_index)` so multi-method hits never double-count unique anomalous records.
- **Forecasting (`services/forecasting.py`):** Compares `Naive` baseline vs `Holt Linear Exponential Smoothing` with chronological holdout MAE/RMSE and normal-residual empirical intervals (`95%`) without inventing certainty bounds.
- **Query Caching (`services/cache_service.py`):** SQLite `v4` TTL/LRU/byte-capped cache keyed by SHA-256(`session_id`, dataset hashes, relationship fingerprints, normalized SQL, `max_query_rows`), invalidated automatically whenever session datasets or relationships change.

---

## 9. Docker Deployment
- **Backend Container:** Hardened non-root `python:3.12-slim` image running Uvicorn (`--host 0.0.0.0 --port 8000 --workers 1 --no-access-log`) with `fonts-dejavu-core` for ReportLab/Matplotlib PDF exports and persistent `/app/data` named volume storage.
- **Frontend Container:** Multi-stage `node:24-alpine` Vite build served by `nginxinc/nginx-unprivileged:1.28-alpine` on `:8080` (mapped to host `:3000`), reverse-proxying `/api/` to `backend:8000` with sanitized `$uri` logs, security headers, and React Router history fallback.

---

## 10. Verified Engineering Results
- **Backend Tests & Coverage:** `112 / 112` Pytest tests passed cleanly on Windows 11 (`20.89s`) and Linux (`22.79s`), `89%` backend line coverage (`6,488` stmts), Ruff clean, `0` `pip-audit` CVEs across `83` packages.
- **Frontend Tests & Audit:** `23 / 23` Vitest tests passed cleanly across `7` suites on `Node v24.24.0`, ESLint/`tsc`/Vite production build clean, `0` `npm audit` CVEs across `396` packages.
- **Standalone Evaluation:** **`16 / 16 (100.0%)`** deterministic offline pass; **`18 / 18 (100.0%)`** across 3 host live Ollama (`qwen3.5:4b`) repetitions (mean `13.43s`); **`6 / 6 (100.0%)`** containerized live Ollama (`qwen3.5:4b`) over Nginx `:3000` (`eval_live_ollama_20261217T193958Z`).
- **Docker, Persistence & CI:** `16/16` `scripts/docker_smoke_test.py` reverse-proxy checks passed, isolated container-recreate volume persistence verified (`PERSISTENCE_VERIFIED=TRUE`), Edge Chromium browser E2E against Docker `:3000` passed (`0` console/page/HTTP errors, `%PDF-` export verified), and GitHub Actions CI (`backend`, `frontend`, `docker`) passed end-to-end on `main`.

---

## 11. Assumptions and Known Limitations
- **Provider Testing Boundary:** Ollama (`qwen3.5:4b`) was verified live across local and containerized end-to-end evaluations; Google Gemini and OpenAI providers were verified via mocked SDK adapter tests cleanly, while live cloud API calls await user-supplied keys.
- **Inference & Grounding Scope:** Automated comparative grounding catches numeric, entity-value, scale, sign, and temporal extrema contradictions and swaps in deterministic summaries when triggered, yet natural-language phrasing from LLMs can still vary—always treat SQL, filters, and data tables as primary evidence rather than assuming universal 100% LLM accuracy.
- **Single-Worker Assumption:** `--workers 1` preserves single-process SQLite WAL write serialization, in-process cache telemetry, and `threading.Timer` DuckDB interrupt coordination cleanly within current container scope.
- **Demo Video Framing:** The 28.03-second GitHub Release demo video uses live Docker + Ollama UI footage with silent waiting intervals transparently trimmed and labeled so viewers see real application behavior within the 10–30 second submission limit.
