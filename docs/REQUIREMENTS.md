# DataLens AI — Requirements & Traceability Matrix

## 1. Document Purpose & Source Verification

This document defines the functional, non-functional, security, UI, testing, and submission requirements for **DataLens AI**, an AI-powered Data Analyst web application built for the Digital Back Office Ltd. hiring assignment.

- **Primary Source Verified:** `D:\PROJECTS\DataLens AI\assignment.pdf` (2 pages, titled *"AI Engineer Assignment"*, Digital Back Office Ltd.) was located in the workspace and read in full (both pages verified visually and via OCR).
- **Secondary Specification:** Project architecture, security, stack, UI, and engineering guardrails specified in the engineering directive.
- **Role Context Note:** `assignment.pdf` is titled *"AI Engineer Assignment"*, while the engineering directive frames the build for the *"Software Engineer Intern hiring assignment at Digital Back Office Ltd."* Both labels refer to the same deliverable specification documented below.

---

## 2. Official Assignment Requirements (`assignment.pdf`)

### 2.1 Core Overview
Build an **AI-powered Data Analyst** enabling users to upload one or more CSV files and interact with the data using natural language. The system must answer questions, generate insights, create visualizations, detect anomalies, and explain its reasoning/methodology using grounded analytical computation—demonstrating a production-ready AI application rather than a thin LLM API wrapper.

### 2.2 Mandatory Core Features (`assignment.pdf`, Page 1)
1. Upload and validate one or more CSV files.
2. Answer questions in natural language.
3. Generate business insights and summaries.
4. Create charts (Bar, Line, Pie, Scatter, etc.).
5. Generate SQL and/or Pandas code when appropriate.
6. Detect anomalies and explain why they were flagged.
7. Explain the reasoning behind responses.
8. Maintain conversation context throughout the session.

### 2.3 Official Example Questions (`assignment.pdf`, Page 1)
These six questions serve as mandatory benchmark acceptance cases:
- `EX-01`: *"Which region generated the highest revenue?"*
- `EX-02`: *"Show monthly sales trends."*
- `EX-03`: *"Which products are underperforming?"*
- `EX-04`: *"What are the top five customers?"*
- `EX-05`: *"Generate SQL for this analysis."* (contextual follow-up)
- `EX-06`: *"Detect anomalies in the dataset."*

### 2.4 Bonus / Optional Features (`assignment.pdf`, Pages 1–2)
Listed in `assignment.pdf`:
- Multi-file analysis
- Dashboard generation
- Data quality checks
- Forecasting
- Agentic workflows
- Tool calling
- Semantic search
- Caching
- Authentication
- Export reports
- Streaming responses
- Observability/Logging
- Evaluation framework

### 2.5 Technical Expectations & Deliverables (`assignment.pdf`, Page 2)
- **Technical Expectations:** Clean modular code, good software engineering practices, proper error handling, documentation, testing (where applicable).
- **Deliverables in GitHub Repository:** Complete source code, README with setup instructions, architecture diagram, screenshots, short demo video (or live app link) in README, Docker support (preferred), sample dataset(s).
- **Submission Items:** GitHub repository link, a **10–30 second demo video** showcasing key features, and assumptions/implementation notes in the README.

---

## 3. Scope Classification & Prioritization

| Tier | Features | Delivery Policy |
|---|---|---|
| **P0 — Mandatory Core & Security** | Multi-CSV upload & validation, schema inference, previews & descriptive stats, grounded NL Q&A, business insights, Bar/Line/Pie/Scatter charts (Plotly), SQL + reference Pandas code display, anomaly detection w/ explanations, evidence-based explanations, session conversation context & follow-ups, SQLGlot + read-only DuckDB sandbox, session isolation, `.env.example`, unit/integration tests. | **Must be 100% implemented and verified.** |
| **P1 — Prioritized Bonus** | Multi-file analysis w/ explicit validated join relationships, automatic dashboard generation, data quality checks, bounded 10-stage LangGraph agentic workflow, structured LLM tool calling, report export (Markdown/JSON/HTML), structured JSON logging, deterministic evaluation framework, dataset/query hash caching. | **Implemented in Phases 3–5 alongside core workspace.** |
| **P2 — Optional Stretch** | Simple baseline forecasting, lightweight authentication, semantic metadata search, SSE response streaming. | **Deferred until all P0 & P1 items pass tests and Docker verification.** |

---

## 4. Detailed Functional & Non-Functional Requirements

### 4.1 Functional Requirements
- **`REQ-CORE-01` Multi-CSV Upload & Validation:** Accept single or multiple `.csv` files via drag-and-drop or file picker; detect UTF-8/UTF-8-BOM/Latin-1 encodings; validate headers, delimiter consistency, non-empty tabular structure, max file size, max row/column bounds; sanitize filenames and SQL table identifiers; reject malformed or unsafe uploads with actionable errors.
- **`REQ-CORE-02` Schema Inference, Previews & Descriptive Statistics:** Automatically infer logical types (`integer`, `float`, `boolean`, `datetime`, `categorical`, `text`), null counts, unique counts, sample rows, and descriptive stats (`min`, `max`, `mean`, `median`, `std`, quantiles, top categories).
- **`REQ-CORE-03` Grounded Natural Language Q&A:** Answer analytical questions using real computed results from validated DuckDB SQL or deterministic Python statistical tools. The LLM must **never** fabricate numeric outputs.
- **`REQ-CORE-04` Business Insights & Summaries:** Synthesize executive findings, key drivers, rankings, and comparisons backed directly by observed metrics.
- **`REQ-CORE-05` Interactive Visualizations:** Generate Plotly-compatible specifications for **Bar**, **Line**, **Pie**, and **Scatter** charts (plus optional Histogram/Box when profiling distributions), populated strictly from executed query results.
- **`REQ-CORE-06` SQL & Equivalent Pandas Code Display:** Expose the actual validated DuckDB SQL executed for the answer, plus an equivalent readable Pandas snippet for user transparency. *(Note: Pandas snippets are reference-only and never dynamically executed.)*
- **`REQ-CORE-07` Statistical Anomaly Detection & Explanations:** Detect numeric and aggregate outliers using deterministic methods (IQR fences, Modified Z-Score via Median Absolute Deviation, and Scikit-learn `IsolationForest` for multivariate anomalies) and explain *why* each record was flagged (observed value, expected range/baseline, deviation factor, contributing feature).
- **`REQ-CORE-08` Evidence-Based Analytical Explanations:** Replace hidden model chain-of-thought with structured analytical evidence: methodology summary, datasets & columns used, applied filters, aggregations/calculations, assumptions, and analytical limitations.
- **`REQ-CORE-09` Session Context & Contextual Follow-ups:** Persist conversation turns, active datasets, and last query artifacts per session in SQLite so follow-ups (e.g., *"Generate SQL for this analysis"*, *"Break that down by category"*) resolve accurately.

### 4.2 Prioritized Bonus Requirements
- **`REQ-BON-01` Multi-File Analysis & Join Validation:** Infer candidate foreign-key/column-name relationships across uploaded CSVs, present join cardinality/match-rate diagnostics, and allow validated `JOIN` queries across active session tables.
- **`REQ-BON-02` Automatic Dashboard Generation:** Auto-generate KPI cards, top categorical/time-series charts, and dataset summary highlights upon dataset upload.
- **`REQ-BON-03` Data Quality Checks:** Compute completeness, duplicate row counts, type-parsing anomalies, mixed-type warnings, negative-value/zero-variance flags, and overall quality score per dataset.
- **`REQ-BON-04` Bounded Agentic Workflow (LangGraph):** Implement a 10-stage state machine with explicit stage transitions, bounded retries (`max_sql_retries=2`), and deterministic failure messages.
- **`REQ-BON-05` Structured Tool Calling:** Provide typed tool abstractions (`inspect_schema`, `execute_readonly_sql`, `detect_anomalies`, `build_chart_spec`, `get_data_quality`) invoked through validated Pydantic schemas.
- **`REQ-BON-06` Report Export:** Export session analyses, SQL evidence, tables, and insight summaries as downloadable Markdown, JSON, or self-contained HTML reports.
- **`REQ-BON-07` Structured Logging:** Emit structured JSON logs with `request_id`, `session_id`, stage latencies, LLM provider metadata, and SQL validation status while redacting secrets and raw cell data.
- **`REQ-BON-08` Evaluation Framework:** Provide reproducible CLI/Pytest evaluation running `sample_data/` against `eval_ground_truth.json` and `EX-01`..`EX-06`.
- **`REQ-BON-09` Caching:** Cache dataset profiles and read-only SQL query results keyed by `(session_id, dataset_content_hashes, normalized_sql)`, invalidated automatically when datasets change.

### 4.3 Security & Isolation Requirements
- **`REQ-SEC-01`**: Never `eval`/`exec` arbitrary LLM-generated Python code.
- **`REQ-SEC-02`**: Parse and validate all SQL with SQLGlot AST inspection against an explicit read-only allowlist.
- **`REQ-SEC-03`**: Isolate DuckDB execution per session/request with `enable_external_access=false`, extension loading disabled, `lock_configuration=true`, memory limit, thread limit, and hard query timeout interrupt.
- **`REQ-SEC-04`**: Enforce session-scoped table access; cross-session table references must fail closed.
- **`REQ-SEC-05`**: Treat CSV contents as untrusted data (prompt-injection framing, truncated metadata previews, CSV formula-injection neutralization on export).
- **`REQ-SEC-06`**: Keep API keys strictly server-side via environment variables (`.env.example` provided; `.env` gitignored); redact credentials from logs and error payloads.

---

## 5. Requirements Traceability Matrix

| Req ID | Source | Priority | Description | Planned Module(s) | Verification | Target Phase |
|---|---|---|---|---|---|---|
| `REQ-CORE-01` | `assignment.pdf` §Core 1 | P0 | Multi-CSV upload, validation, sanitization | `api/routes/datasets.py`, `services/csv_ingestion.py`, `components/upload/` | `test_csv_ingestion.py`, UI upload test | Phase 2, Phase 4 |
| `REQ-CORE-02` | Prompt + `assignment.pdf` | P0 | Schema inference, previews, descriptive stats | `services/csv_ingestion.py`, `services/profiler.py`, `pages/DatasetsPage.tsx` | `test_csv_ingestion.py`, `test_api_integration.py` | Phase 2, Phase 4 |
| `REQ-CORE-03` | `assignment.pdf` §Core 2 | P0 | Grounded NL Q&A from computed tool data | `agent/graph.py`, `agent/nodes.py`, `services/duckdb_engine.py` | `test_analytics_correctness.py`, `run_eval.py` | Phase 3 |
| `REQ-CORE-04` | `assignment.pdf` §Core 3 | P0 | Business insights & summaries | `agent/nodes.py`, `services/dashboard_service.py` | `test_agent_workflow.py`, `run_eval.py` | Phase 3, Phase 5 |
| `REQ-CORE-05` | `assignment.pdf` §Core 4 | P0 | Bar, Line, Pie, Scatter Plotly charts | `services/chart_builder.py`, `components/charts/PlotlyChart.tsx` | `test_chart_builder.py`, Vitest chart test | Phase 3, Phase 4 |
| `REQ-CORE-06` | `assignment.pdf` §Core 5 | P0 | Validated SQL + reference Pandas code | `services/sql_validator.py`, `services/pandas_generator.py`, `SqlCodePanel.tsx` | `test_sql_validator.py`, `test_agent_workflow.py` | Phase 2, Phase 3 |
| `REQ-CORE-07` | `assignment.pdf` §Core 6 | P0 | Anomaly detection (IQR, MAD, IsolationForest) + reasons | `services/anomaly_detector.py`, `api/routes/anomalies.py`, `AnomaliesPage.tsx` | `test_anomaly_detector.py`, `EX-06` eval | Phase 5 |
| `REQ-CORE-08` | `assignment.pdf` §Core 7 + Prompt | P0 | Evidence-based analytical methodology & limitations | `models/schemas.py`, `agent/nodes.py`, `EvidencePanel.tsx` | `test_agent_workflow.py`, UI render test | Phase 3, Phase 4 |
| `REQ-CORE-09` | `assignment.pdf` §Core 8 | P0 | Session persistence & contextual follow-ups | `storage/sqlite_store.py`, `agent/state.py`, `hooks/useSession.ts` | `test_session_isolation.py`, `EX-05` eval | Phase 1, Phase 3 |
| `REQ-EX-01..06` | `assignment.pdf` §Examples | P0 | All 6 official benchmark questions verified | `sample_data/*.csv`, `eval/run_eval.py`, `eval/ground_truth.py` | `eval/run_eval.py`, `test_agent_and_memory.py` | Phase 5–6 |
| `REQ-BON-01` | `assignment.pdf` §Bonus 1 | P1 | Multi-file join relationship inference & SQL joins | `services/profiler.py`, `services/sql_validator.py`, `DatasetsPage.tsx` | `test_multifile_joins.py` | Phase 2, Phase 5 |
| `REQ-BON-02` | `assignment.pdf` §Bonus 2 | P1 | Auto-generated KPI & chart dashboard | `services/dashboard_service.py`, `DashboardPage.tsx` | `test_api_integration.py`, Vitest | Phase 5 |
| `REQ-BON-03` | `assignment.pdf` §Bonus 3 | P1 | Data quality checks & scoring | `services/profiler.py`, `QualityPage.tsx` | `test_csv_ingestion.py`, `test_api_integration.py` | Phase 2, Phase 5 |
| `REQ-BON-04/05` | `assignment.pdf` §Bonus 5–6 | P1 | Bounded 10-stage LangGraph + structured tool calling | `agent/graph.py`, `agent/tools.py`, `llm/*.py` | `test_agent_workflow.py` | Phase 3 |
| `REQ-BON-06` | `assignment.pdf` §Bonus 10 | P1 | Markdown / JSON / HTML report export | `services/report_service.py`, `api/routes/reports.py` | `test_api_integration.py` | Phase 5 |
| `REQ-BON-07` | `assignment.pdf` §Bonus 12 | P1 | Structured JSON logging w/ secret redaction | `app/logging_config.py` | Logging & redaction unit tests | Phase 1, Phase 6 |
| `REQ-BON-08` | `assignment.pdf` §Bonus 13 | P1 | Standalone evaluation suite (offline + live) | `eval/run_eval.py`, `eval/benchmarks.json`, `eval/ground_truth.py` | CLI `--strict` offline & live runs | Phase 6 |
| `REQ-BON-09` | `assignment.pdf` §Bonus 8 | P1 | Hash-based SQL/profile caching | `services/cache_service.py`, `storage/sqlite_store.py` | Cache hit/invalidation unit tests | Phase 5 |
| `REQ-SEC-01..06` | Master Prompt §Security | P0 | SQLGlot allowlist, DuckDB lock-down, no Python `exec`, isolation, prompt safety | `sql_validator.py`, `duckdb_engine.py`, `llm/prompts.py`, `config.py` | `test_sql_validator.py`, `test_duckdb_security.py`, `test_session_isolation.py` | Phase 1–6 |
| `REQ-SUB-01..08` | `assignment.pdf` §Deliverables | P0 | Source repo, README, Mermaid diagram, Docker, sample data, screenshots, 10–30s demo video, CI | `README.md`, `docker-compose.yml`, `.github/workflows/ci.yml`, `sample_data/` | CI workflow, Docker build, manual review | Phase 6, Phase 7 |

---

## 6. Key Assumptions & Design Decisions

1. **No User Authentication in Default Local Deployment:** `assignment.pdf` lists Authentication as optional. To keep onboarding zero-friction for reviewers while protecting session boundaries, DataLens AI uses server-generated cryptographically random UUID `session_id` tokens with strict per-session storage and table isolation. Authentication can be layered later via API middleware without schema changes.
2. **Display-Only Pandas Code Generation:** Executing LLM-generated arbitrary Python violates security requirements. All dynamic query execution uses SQLGlot-validated read-only DuckDB SQL or deterministic pre-written Python statistical routines (`numpy`, `pandas`, `scikit-learn`). Equivalent Pandas expressions are deterministically formatted/translated for user transparency and copyability only.
3. **LLM Provider Abstraction Without Heavy Chain Wrappers:** Rather than depending on multiple third-party LangChain provider wrapper packages that frequently introduce dependency conflicts, DataLens AI implements a clean `LLMProvider` protocol backed directly by `google-genai` (Gemini), `openai` (OpenAI), `httpx` (Ollama `/api/chat`), and a deterministic `MockLLMProvider` for automated tests, orchestrated inside LangGraph `StateGraph`.
4. **Evidence Over Chain-of-Thought:** Per the prompt directive, raw model reasoning tokens are never exposed. Instead, every analytical response returns a structured `AnalyticalEvidence` object containing methodology, tables/columns inspected, filters, SQL, calculations, and limitations.


---

## Phase 5 Implementation Traceability Addendum

- **Generalized Business Metric Resolution (`metric_resolver.py`):** Implemented schema-aware `MetricResolver` + SQLGlot `validate_sql_metric_alignment` supporting `underperformance`, `profit`, `revenue`, `profit_margin`, `growth`, `customer_value`, derivable `revenue - cost`, explicit metric overrides, and ambiguity clarification across arbitrary dataset schemas (`EX-03` resolved cleanly against live Ollama `qwen3.5:4b` and unrelated `clinic_services` schema).
- **Strengthened Numerical & Entity Grounding (`grounding.py`):** Added sentence-level verification covering invented figures, wrong entity-value binding, ranking contradictions, unsupported percentages, empty/truncated claims, ~1000x scale/unit mismatches, omitted negative signs, and deterministic evidence-based fallback prose.
- **Automatic Dashboard & Filters (`dashboard_service.py`, `OverviewPage.tsx`):** Schema-aware KPI and chart generation across varied dataset domains, additive vs non-additive measure handling, server-validated date/category filtering, SQLite persistence (`dashboards`), widget SQL inspection, and automatic invalidation when datasets or relationships change.
- **Enhanced Anomaly, Quality & Relationship Workbenches:** Added `(dataset_id, row_index)` unique anomalous record deduplication, sensitivity controls, CSV export (`AnomaliesPage.tsx`), aggregated session quality + cross-dataset referential diagnostics (`QualityService`, `QualityPage.tsx`), pure SVG `<RelationshipGraph>`, and bounded DuckDB join preview with multiplication/inflation warnings (`RelationshipsTab`).
- **Session-Scoped Query Cache (`cache_service.py`, `SettingsPage.tsx`):** Implemented SQLite-backed SHA-256 content-hashed query caching with TTL expiration, LRU entry/byte caps, explicit hit/miss observability, cross-session isolation, and invalidation on dataset/relationship/session changes.
- **Deterministic Report Compilation (`report_service.py`, `ReportsPage.tsx`) & Optional Forecasting (`forecasting.py`):** Implemented ReportLab + headless Matplotlib PDF/Markdown/HTML/CSV reporting with session confinement, size/row/chart bounds, CSP-hardened HTML, CSV formula neutralization, and classical statistical `Naive` vs `Holt Linear Exponential Smoothing` forecasting with chronological holdout MAE/RMSE.
- **Implemented in Phases 6–6.1 / Pending Phase 7:** `eval/run_eval.py` standalone benchmark CLI, `Dockerfile` / `docker-compose.yml` / `nginx/nginx.conf`, and `.github/workflows/ci.yml` were implemented and verified in Phases 6–6.1; only the 10–30s demo video recording remains pending for final submission.
