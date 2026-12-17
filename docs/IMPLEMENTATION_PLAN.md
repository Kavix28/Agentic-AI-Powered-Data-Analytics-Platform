# DataLens AI — 3-Day Implementation Plan

## 1. Delivery Strategy & Cadence

With a strict **3-day deadline**, execution prioritizes **P0 mandatory requirements + security + testing** before **P1 prioritized bonus features**, verifying every phase before proceeding.

| Day | Focus | Target Phases |
|---|---|---|
| **Day 1** | Foundation, Security Core, Ingestion, SQL Engine & Tests | Phase 1, Phase 2 |
| **Day 2** | LLM Abstraction, 10-Stage LangGraph Agent, Frontend Core Workspace | Phase 3, Phase 4 |
| **Day 3** | Bonus Workbenches (Dashboard, Anomalies, Quality, Multi-File, Export, Cache), Evaluation, Docker, CI, Docs & Demo | Phase 5, Phase 6, Phase 7 |

---

## 2. Phase Breakdown & Acceptance Criteria

### Phase 0 — Requirements & Architecture Planning *(Current — Completed)*
- **Outputs:** `.gitignore`, Git initialization, `docs/REQUIREMENTS.md`, `docs/ARCHITECTURE.md`, `docs/API_CONTRACT.md`, `docs/SECURITY.md`, `docs/TESTING_STRATEGY.md`, `docs/IMPLEMENTATION_PLAN.md`, `docs/PROGRESS.md`.
- **Gate:** Explicit user review and approval before writing application code.

---

### Phase 1 — Backend & Frontend Scaffolding + Core Security Foundations *(Day 1 Morning)*
- **Tasks:**
  1. Create `.env.example`, `backend/pyproject.toml`, verify exact compatible dependency versions on Python `3.12.10` and Node `v26.15.0`.
  2. Implement `backend/app/config.py`, `logging_config.py` (JSON logging + secret redaction), `main.py` (lifespan, CORS, uniform error handlers), and `health.py`.
  3. Implement `storage/sqlite_store.py` (schema initialization, sessions, datasets, messages, cache) and `storage/file_store.py`.
  4. Implement `api/routes/sessions.py` and `api/deps.py`.
  5. Initialize `frontend/` (Vite + React + TypeScript + Tailwind + shadcn/ui base components + Vitest setup).
- **Acceptance Criteria:**
  - `GET /api/v1/health` returns `200 OK` with zero secrets exposed.
  - `POST / GET / DELETE /api/v1/sessions` persists and cleans up isolated sessions.
  - `pytest` and `vitest` baseline smoke tests pass; `vite build` succeeds.

---

### Phase 2 — CSV Ingestion, Profiling, SQLGlot Validator & Sandboxed DuckDB *(Day 1 Afternoon)*
- **Tasks:**
  1. Implement `services/csv_ingestion.py` (encoding/BOM, strict validation, filename & table/col identifier sanitization).
  2. Implement `services/profiler.py` (column types, descriptive stats, data quality checks, candidate join-key relationship detection).
  3. Implement `services/sql_validator.py` (SQLGlot AST parser, single-statement check, read-only allowlist, table/session scoping, `LIMIT` capping).
  4. Implement `services/duckdb_engine.py` (ephemeral `:memory:` load, `lock_configuration=true`, `enable_external_access=false`, memory limit, interrupt timeout).
  5. Implement `api/routes/datasets.py` and create deterministic `sample_data/*.csv` + `eval_ground_truth.json`.
  6. Write tests: `test_csv_ingestion.py`, `test_sql_validator.py`, `test_duckdb_security.py`, `test_session_isolation.py`, `test_multifile_joins.py`.
- **Acceptance Criteria:**
  - Uploading `sample_data/*.csv` returns accurate schemas, previews, stats, quality scores, and auto-detected `product_id`/`customer_id` relationships.
  - Adversarial SQL (`DROP`, `ATTACH`, `COPY`, `read_csv`, `PRAGMA`, `;`, cross-session table) is 100% rejected.
  - All Phase 2 pytest suites pass.

---

### Phase 3 — LLM Provider Abstraction, Tools & 10-Stage LangGraph Agent *(Day 2 Morning)*
- **Tasks:**
  1. Implement `llm/base.py`, `gemini_provider.py` (`google-genai`), `openai_provider.py`, `ollama_provider.py` (`httpx`), `factory.py`, and `prompts.py`.
  2. Implement `services/pandas_generator.py` (display-only reference Pandas code) and `services/chart_builder.py` (`bar`, `line`, `pie`, `scatter`, `histogram`, `box`).
  3. Implement `services/anomaly_detector.py` (IQR, MAD Modified Z-Score, Scikit-learn `IsolationForest` + plain-language quantitative explanations).
  4. Implement `agent/state.py`, `agent/tools.py`, `agent/nodes.py` (all 10 stages + bounded retry `max=2`), and `agent/graph.py`.
  5. Implement `api/routes/chat.py` and `GET /sessions/{id}/messages`.
  6. Write `MockLLMProvider`, `test_anomaly_detector.py`, `test_chart_builder.py`, `test_analytics_correctness.py`, `test_agent_workflow.py`.
- **Acceptance Criteria:**
  - All 6 `assignment.pdf` Example Questions (`EX-01`..`EX-06`) execute end-to-end with grounded numeric outputs, SQL, reference Pandas, Plotly chart specs, and `AnalyticalEvidence`.
  - Follow-up context (`EX-05`) resolves against prior turn; bounded retries fail cleanly without hallucinating numbers.

---

### Phase 4 — Frontend SaaS Workspace & Core Analyst Flows *(Day 2 Afternoon)*
- **Tasks:**
  1. Build responsive desktop-first layout (`Sidebar`, `Header`, `ThemeToggle` for dark/light themes, `useSession` hook).
  2. Build `components/upload/CsvDropzone.tsx` (multi-file drag-and-drop + validation error display).
  3. Build `components/charts/PlotlyChart.tsx` wrapping `plotly.js-dist-min` reactively to dark/light themes.
  4. Build `pages/AnalystPage.tsx` (chat thread, suggested question chips, result tables, expandable SQL/Pandas panel, structured Evidence accordion, Plotly visualization card, loading skeletons, empty states).
  5. Build `pages/DatasetsPage.tsx` (dataset switcher, schema table, preview grid, descriptive stats, relationship join summary).
- **Acceptance Criteria:**
  - Full interactive flow works in browser against live FastAPI backend: upload CSV(s) -> inspect schema -> click suggested question or ask custom question -> inspect chart, table, SQL, and analytical evidence.

---

### Phase 5 — Prioritized Bonus Workbenches, Caching & Export *(Day 3 Morning)*
- **Tasks:**
  1. Implement `services/cache_service.py` (hash-keyed query/profile cache + auto-invalidation on dataset upload/delete).
  2. Implement `services/dashboard_service.py` + `api/routes/dashboard.py` + `pages/DashboardPage.tsx`.
  3. Implement `api/routes/anomalies.py` + `pages/AnomaliesPage.tsx` (method selector: Auto/IQR/MAD/IsolationForest, severity badges, highlight Plotly chart, explanation drawer).
  4. Implement `services/report_service.py` + `api/routes/reports.py` + `pages/QualityPage.tsx` (quality diagnostics + Markdown/JSON/HTML export downloads).
  5. Add `test_api_integration.py` covering dashboard, anomalies, caching, and report export, plus Vitest UI tests.
- **Acceptance Criteria:**
  - Every page (`Analyst`, `Datasets`, `Dashboard`, `Anomalies`, `Quality & Export`) operates cleanly with real data, loading skeletons, and error handling.
  - All backend `pytest` and frontend `vitest` tests pass.

---

### Phase 6 — Evaluation Suite, Dockerization & CI Verification *(Day 3 Afternoon)*
- **Tasks:**
  1. Implement `backend/eval/run_eval.py` and run deterministic evaluation against `sample_data/eval_ground_truth.json`.
  2. Create `backend/Dockerfile`, `frontend/Dockerfile`, `frontend/nginx.conf`, and `docker-compose.yml`.
  3. Create `.github/workflows/ci.yml`.
  4. Verify full containerized startup (`docker-compose up --build`), live API health, frontend UI rendering, and clean `.venv` + `npm run build`.
- **Acceptance Criteria:**
  - CI checks (`ruff`, `pytest`, `eval`, `tsc`, `vitest`, `vite build`) pass with zero errors.
  - Docker Compose stack builds and serves both frontend and backend reliably.

---

### Phase 7 — Final Documentation, Screenshots, Demo Video & Submission Polish *(Day 3 Late Afternoon)*
- **Tasks:**
  1. Author comprehensive `README.md` (overview, features, Mermaid architecture diagram, local & Docker setup, API summary, sample datasets, assumptions, known limitations, screenshots, demo video placeholder/link).
  2. Capture clean application screenshots (light & dark themes across Analyst, Dashboard, Anomalies, Quality/Datasets views).
  3. Prepare 10–30 second demo walkthrough script / record demo video (or notify user to record/verify final asset if interactive desktop recording is required).
  4. Run final security & credential hygiene audit (`git status`, no leaked keys, `assignment.pdf` ignored).
- **Acceptance Criteria:**
  - All submission deliverables from `assignment.pdf` Page 2 accounted for and verified.
