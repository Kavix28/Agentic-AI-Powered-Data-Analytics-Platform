# DataLens AI — System Architecture

## 1. Architectural Style & Principles

DataLens AI is designed as a **clean, modular monolith**—avoiding unnecessary microservices, message brokers, or distributed infrastructure while maintaining crisp separation of concerns across API transport, analytical engines, agent orchestration, LLM providers, and persistence.

Core engineering principles:
- **SOLID & Dependency Injection:** FastAPI `Depends` injects configured `SessionStore`, `FileStore`, `LLMProvider`, `DuckDBEngine`, and `AnalystGraph` instances cleanly so every layer is unit-testable with mocks.
- **Deterministic Computation First:** LLMs translate intent, select tools, draft SQL, and narrate verified outputs—**never** compute numbers.
- **Defense in Depth:** CSV ingestion sanitization, prompt-injection isolation, SQLGlot AST allowlisting, DuckDB configuration locking, and session-scoped storage form independent security layers.
- **Zero Fabricated Metrics:** Every number presented in UI cards, charts, anomaly explanations, or prose traces directly to an executed query or statistical routine.

---

## 2. High-Level Production System Architecture

```mermaid
flowchart TB
    subgraph Client["Host / Browser Environment"]
        Browser["React + TypeScript + Vite + Tailwind + Plotly.js"]
        HostOllama["Host Ollama Service (optional :11434)"]
    end

    subgraph DockerNet["Docker Compose Network (datalens-net)"]
        subgraph FE["frontend container (non-root Nginx :8080)"]
            Nginx["Nginx Reverse Proxy (/ SPA, /api/* Proxy, CSP)"]
        end

        subgraph BE["backend container (non-root python:3.12-slim :8000, 1 worker)"]
            Routes["FastAPI Routers (/api/v1)"]
            Auth["Session Auth Guard (X-Session-ID + SHA-256 X-Session-Token)"]
            Core["CSV Ingestion + Pandas Profiling + Anomaly Detector + Forecast + Reports"]
            SQLVal["SQLGlot AST Allowlist + CacheService"]
            Duck["Ephemeral Locked :memory: DuckDB Engine"]
            LG["10-Stage LangGraph + MetricResolver + Grounding Auditor"]
            LLM["LLM Provider Abstraction (Gemini | OpenAI | Ollama | Mock)"]
        end

        subgraph Vol["Docker Named Volume (datalens_data:/app/data)"]
            SQLite[("SQLite v4 WAL (Sessions, Datasets, Dashboards, Cache, Reports)")]
            FS[("Path-Confined CSV Uploads & PDF/HTML/MD/CSV Exports")]
        end
    end

    Browser -->|"HTTP :3000 (/, /api/*, X-Session-Token)"| Nginx
    Nginx -->|"/api/* proxy"| Routes --> Auth
    Auth --> Core & LG
    LG --> LLM
    LLM -.->|"host.docker.internal:11434"| HostOllama
    LG --> SQLVal --> Duck
    Core & SQLVal --> SQLite
    Core & Duck --> FS
```

> **Verified Production Deployment Notes (Phase 6.1):** Built and verified on Docker Desktop `4.98.0` (`Engine 29.9.2`, `Compose v5.6.1`, `WSL 2`). On Docker Desktop Windows, `host.docker.internal:11434` resolves internally via `192.168.65.254` to host Ollama bound on `127.0.0.1:11434`. Single-worker Uvicorn (`--workers 1`) and `datalens_data:/app/data` preserve SQLite v4 WAL, uploaded CSVs, dashboards, reports, and cache coherently across container restarts and recreation.

---

## 3. Repository Directory Structure

```text
DataLens AI/
├── .github/
│   └── workflows/
│       └── ci.yml                      # Backend, Frontend & Docker Compose integration jobs
├── .gitignore                          # Excludes assignment.pdf, .env, venv, node_modules, uploads, DBs
├── .dockerignore                       # Root Docker build context exclusions
├── .env.example                        # Safe template for LLM providers, limits, and Docker port
├── docker-compose.yml                  # Backend, Frontend/Nginx & optional Ollama profile stack
├── nginx/
│   └── nginx.conf                      # Reverse proxy (/ -> SPA, /api -> backend:8000, security headers)
├── README.md                           # Overview, Quickstarts, Mermaid diagrams, Eval, Troubleshooting
├── eval/
│   ├── benchmarks.json                 # 16 assignment, generalized analytical, security & infra cases
│   ├── ground_truth.py                 # Independent CSV ground-truth & latency percentile calculations
│   ├── run_eval.py                     # Standalone CLI runner (offline mock & live Ollama/Gemini/OpenAI)
│   ├── fixtures/                       # Synthetic non-retail (clinic, sensor) & prompt-injection CSVs
│   ├── results/                        # Sanitized JSON, CSV & Markdown evaluation reports
│   └── README.md
├── scripts/
│   ├── common.ps1, setup.ps1, test.ps1 # Windows dev setup, runtime bootstrap & verification
│   ├── start-backend.ps1, start-frontend.ps1
│   ├── generate_sample_data.py         # Deterministic CSV fixture generator (seed=42)
│   └── docker_smoke_test.py            # Live reverse-proxy HTTP smoke verification suite
├── docs/                               # Architecture, requirements, API, security, testing, screenshots
│   ├── REQUIREMENTS.md
│   ├── ARCHITECTURE.md
│   ├── IMPLEMENTATION_PLAN.md
│   ├── API_CONTRACT.md
│   ├── SECURITY.md
│   ├── TESTING_STRATEGY.md
│   └── PROGRESS.md
├── sample_data/                        # Reproducible sample datasets + ground-truth assertions
│   ├── sales.csv
│   ├── products.csv
│   ├── customers.csv
│   ├── sales_with_quality_issues.csv
│   └── eval_ground_truth.json
├── backend/
│   ├── Dockerfile                      # Non-root python:3.12-slim + single Uvicorn worker + healthcheck
│   ├── .dockerignore
│   ├── pyproject.toml                  # Dependencies, pytest, ruff settings
│   ├── requirements.txt                # Reproducible pinned requirements
│   ├── app/
│   │   ├── main.py                     # FastAPI app factory, lifespan, middleware, error handlers
│   │   ├── core/
│   │   │   ├── config.py               # Pydantic Settings (LLM config, privacy flags, DuckDB bounds)
│   │   │   ├── exceptions.py           # Typed AppError envelope
│   │   │   ├── ids.py                  # UTC timestamps & CSPRNG sess_<32-hex> helpers
│   │   │   └── logging.py              # JSON structured logging + secret/session redaction
│   │   ├── schemas/                    # Pydantic v2 API request/response models
│   │   │   ├── common.py, health.py, session.py
│   │   │   ├── dataset.py, relationship.py, analysis.py
│   │   │   ├── dashboard.py, report.py, forecast.py
│   │   │   └── chat.py, chart.py, anomaly.py
│   │   ├── repositories/
│   │   │   ├── sqlite_db.py            # SQLite manager, explicit transactions, schema migrations (v4)
│   │   │   ├── session_repo.py         # Session CRUD + SHA-256 token_hash
│   │   │   ├── dataset_repo.py         # Dataset, column, dashboard & cache invalidation CRUD
│   │   │   ├── relationship_repo.py    # Multi-dataset join relationship CRUD + invalidation
│   │   │   ├── dashboard_repo.py       # Persisted automatic dashboard configurations
│   │   │   ├── report_repo.py          # Confined report artifact metadata CRUD
│   │   │   └── conversation_repo.py    # Messages, analysis_runs observability, dataset invalidation
│   │   ├── services/
│   │   │   ├── file_store.py           # Session-confined CSV & report storage cleanup
│   │   │   ├── session_service.py      # Session lifecycle, token verification & expiry
│   │   │   ├── schema_inference.py     # Identifier sanitization & type inference
│   │   │   ├── profiler.py             # Descriptive stats & 10 deterministic quality checks
│   │   │   ├── quality_service.py      # Aggregated session quality & cross-dataset integrity
│   │   │   ├── csv_ingestion.py        # Streamed CSV validation, parsing & atomic storage
│   │   │   ├── relationship_detector.py# Candidate join detection, bounded join preview & risks
│   │   │   ├── sql_validator.py        # SQLGlot AST allowlist & scope validator
│   │   │   ├── cache_service.py        # Session-scoped SQLite TTL/LRU analytical cache
│   │   │   ├── duckdb_engine.py        # Locked ephemeral :memory: DuckDB query runner
│   │   │   ├── pandas_generator.py     # Read-only display Pandas reference generator
│   │   │   ├── chart_builder.py        # JSON-safe Plotly chart spec builder
│   │   │   ├── anomaly_detector.py     # IQR, MAD & deterministic Isolation Forest + dedup
│   │   │   ├── metric_resolver.py      # Generalized business metric resolver & SQL alignment check
│   │   │   ├── grounding.py            # Strict sentence/entity/ranking/scale grounding audit
│   │   │   ├── dashboard_service.py    # Schema-aware automatic dashboard & filter engine
│   │   │   ├── report_service.py       # Deterministic ReportLab + Matplotlib report exporter
│   │   │   └── forecasting.py          # Classical time-series forecasting & holdout metrics
│   │   ├── providers/
│   │   │   ├── base.py                 # BaseLLMProvider, retry backoff, strict JSON validation
│   │   │   ├── gemini_provider.py      # Google Gemini (google-genai)
│   │   │   ├── openai_provider.py      # OpenAI (openai SDK strict structured parse)
│   │   │   ├── ollama_provider.py      # Ollama local REST (/api/chat via httpx)
│   │   │   ├── mock_provider.py        # Deterministic MockLLMProvider (opt-in / tests only)
│   │   │   ├── factory.py              # Environment-driven provider & privacy mode factory
│   │   │   └── prompts.py              # Untrusted-data-safe analytical prompt templates
│   │   ├── tools/
│   │   │   └── registry.py             # Typed 10-tool allowlisted session-scoped registry
│   │   ├── agents/
│   │   │   ├── state.py                # Typed LangGraph AgentState
│   │   │   ├── nodes.py                # 10 workflow stages + join risk + metric/grounding checks
│   │   │   └── graph.py                # Compiled LangGraph StateGraph w/ bounded retries
│   │   └── api/
│   │       ├── deps.py                 # DI wiring + verify_session_access (ID + token_hash)
│   │       └── v1/
│   │           ├── router.py
│   │           └── endpoints/          # health, providers, sessions, datasets, quality, relationships,
│   │                                   # dashboards, analysis, anomalies, chat, reports, forecast
│   └── tests/
│       ├── conftest.py
│       ├── test_config_and_logging.py
│       ├── test_database.py
│       ├── test_health_and_sessions.py
│       ├── test_csv_ingestion.py
│       ├── test_schema_and_profiling.py
│       ├── test_sql_validator.py
│       ├── test_duckdb_security_and_execution.py
│       ├── test_relationship_detection.py
│       ├── test_api_integration.py
│       ├── test_llm_providers.py
│       ├── test_chart_builder.py
│       ├── test_anomaly_detector.py
│       ├── test_agent_and_memory.py
│       ├── test_chat_api_integration.py
│       ├── test_metric_and_grounding.py
│       ├── test_phase5_workbenches.py
│       └── test_production_security_and_eval.py
└── frontend/
    ├── Dockerfile                      # Multi-stage Node 24 builder -> unprivileged Nginx runtime
    ├── .dockerignore
    ├── public/
    │   ├── favicon.svg
    │   └── sample-data/                # Bundled synthetic sales/customers/products CSVs for "Try sample data"
    ├── package.json
    ├── tsconfig.app.json / tsconfig.node.json
    ├── eslint.config.js                # ESLint 10 + React Hooks v7 + React Refresh rules
    ├── vite.config.ts
    ├── index.html
    └── src/
        ├── main.tsx
        ├── App.tsx                     # QueryClient + SessionProvider + lazy route splitting + Toaster
        ├── index.css                   # Design tokens (#0F172A, #1E293B, #F8FAFC, #14B8A6, #6366F1)
        ├── test-setup.ts
        ├── types/api.ts                # Strictly typed Pydantic-aligned API contracts
        ├── services/api.ts             # Fetch client w/ X-Session-ID & X-Session-Token headers
        ├── context/
        │   ├── sessionContextStore.ts  # React Context definition + Query cache clear on reset
        │   └── SessionContext.tsx      # Session lifecycle, restoration, datasets & provider status
        ├── hooks/
        │   ├── useSession.ts
        │   └── useTheme.ts             # light/dark/system persistence + matchMedia subscription
        ├── lib/
        │   ├── utils.ts
        │   ├── format.ts               # Bytes, dates, cell formatting, maskIdentifier
        │   ├── exportCsv.ts            # Formula-injection-safe CSV/TSV export
        │   ├── chartUtils.ts           # Plotly spec validator & image/script sanitization
        │   └── sampleData.ts           # Bundled synthetic CSV File fetcher
        ├── components/
        │   ├── ui/                     # Accessible Tailwind/shadcn primitives (button, card, badge, tabs, dialog)
        │   ├── layout/AppShell.tsx     # Collapsible sidebar, mobile drawer, masked session, theme toggle
        │   ├── upload/CsvDropzone.tsx  # Drag-and-drop multi-CSV queue + partial-success diagnostics
        │   ├── relationships/RelationshipGraph.tsx # Lightweight pure-React SVG join topology graph
        │   ├── charts/PlotlyChart.tsx  # Lazy plotly.js-dist-min canvas + ResizeObserver + PNG/fullscreen
        │   ├── chat/                   # ChatMessage, AssistantResponse, InsightCard, ResultTable,
        │   │                           # EvidencePanel, ExecutionDetails (incl. Cache Hit badge),
        │   │                           # AnomalySummary, SuggestedFollowUps, LoadingMessage, ErrorMessage
        │   └── common/                 # SafeMarkdown (HTML disabled), CodePanel, EmptyState, ErrorBanner
        └── pages/
            ├── OverviewPage.tsx        # Automatic Dashboard Workbench, server filters & Time-Series Forecast
            ├── AnalystPage.tsx         # Conversational workspace, context panel, composer, benchmarks
            ├── DatasetsPage.tsx        # Upload dropzone + 5-tab Explorer + RelationshipGraph & Join Preview
            ├── AnomaliesPage.tsx       # Dataset anomaly scanner (unique dedup, sensitivity, CSV export)
            ├── QualityPage.tsx         # Session & cross-dataset quality diagnostics + transparent formula
            ├── ReportsPage.tsx         # Deterministic PDF/Markdown/HTML/CSV report compiler & live preview
            └── SettingsPage.tsx        # Provider status, Query Cache telemetry/clear, session reset & security
```

---

## 4. Bounded 10-Stage LangGraph Agent Workflow

```mermaid
flowchart TD
    S1["1. Understand Question & Load Context / Datasets"] -->|No Datasets| S9["9. Grounded Failure Response"]
    S1 -->|Datasets Present| S2["2. Dataset & Schema Selection (Planner LLM)"]
    S2 --> S3["3. Structured Analytical Plan Validation"]
    S3 --> S4["4. Tool Routing Selection"]
    S4 -->|SQL / Join Query| S5["5. Schema-Aware DuckDB SQL Generation"]
    S4 -->|Anomaly / Quality / Profile / Follow-up SQL / Clarify| S6B["6b. Direct Allowlisted Tool or Clarify"]
    S5 --> S6["6. M2M Join Check + SQLGlot AST Allowlist + DuckDB"]
    S6 -->|"Validation/Exec Error & retries <= 2"| S5
    S6 -->|Retries Exhausted| S9
    S6 -->|Success| S7["7. Result Verification & Display Pandas Code"]
    S6B --> S7
    S7 --> S8["8. Plotly Chart Spec Build (Validated Axes Only)"]
    S8 --> S9["9. Grounded Narrative + Numeric Grounding Check + Evidence"]
    S9 --> S10["10. Persist Messages, Analysis Run & Cache (SQLite v4)"]
```

### Stage Responsibilities
1. **Question Understanding & Intent Classification:** Classify intent (`sql_analytics`, `follow_up_code`, `multi_file_join`, `anomaly_detection`, `data_quality`, `business_summary`, `out_of_scope`), resolve coreferences from recent session turns (e.g., *"this analysis"* -> previous executed SQL & table), and produce structured intent output.
2. **Dataset & Schema Selection:** Select relevant active session tables and confirmed/inferred join relationships based on question entities and column names; exclude unrelated tables to minimize prompt context.
3. **Structured Analytical Planning:** Formulate a deterministic JSON analytical plan (`goal`, `metrics`, `dimensions`, `filters`, `sort_limit`, `requires_chart`, `requires_sql`, `requires_anomaly_scan`).
4. **Tool Selection:** Route to either `execute_readonly_sql`, `detect_anomalies`, `get_dataset_quality`, or `reuse_previous_sql` (for pure code-explanation follow-ups like `EX-05`).
5. **SQL Generation:** Draft read-only DuckDB SQL using exact sanitized table/column names. Generate display-only equivalent Pandas code from the validated analytical plan/SQL structure.
6. **SQL Validation & Secure Execution:** Parse with SQLGlot AST allowlist, verify session table ownership, inject bounded row limit, check hash cache, execute inside locked-down DuckDB with interrupt timeout. On validation/execution error with `retry_count < 2`, feed deterministic error feedback back to Stage 5; otherwise fail gracefully.
7. **Result Verification:** Verify non-empty/valid shape, check zero-row or truncation warnings, compute quick sanity metadata (row count returned, column types, execution duration).
8. **Visualization Selection:** Map result shape + user intent into Bar, Line, Pie, or Scatter chart specs using `ChartBuilder` (only when charted axes/series exist in actual result columns).
9. **Grounded Answer & Evidence Generation:** Pass *only* verified tool outputs, row slices (bounded), and metadata to the LLM to synthesize executive insights, direct answer, and structured `AnalyticalEvidence` (`methodology`, `datasets_used`, `columns_used`, `filters`, `calculations`, `assumptions`, `limitations`).
10. **Session Context Update:** Persist user prompt, assistant response, SQL, Pandas snippet, chart specs, evidence payload, and updated conversation summary into SQLite.

---

## 5. Data Ingestion & Security Sequence

```mermaid
sequenceDiagram
    participant U as User / Browser
    participant API as FastAPI Datasets Route
    participant CSV as CSV Ingestion & Profiler
    participant DB as SQLite + Session FileStore
    participant Duck as Ephemeral Locked DuckDB

    U->>API: POST /sessions/{id}/datasets (CSV file)
    API->>CSV: Validate size, encoding, headers, rows
    CSV->>CSV: Sanitize table/col identifiers + infer types & quality
    CSV->>DB: Save sanitized CSV + dataset metadata + profile
    API-->>U: 201 Created (DatasetSummary + Quality + Suggested Questions)

    U->>API: POST /sessions/{id}/chat ("Which region generated highest revenue?")
    API->>Duck: Load only session datasets into ephemeral :memory: connection
    Duck->>Duck: SET enable_external_access=false, lock_configuration=true
    API->>Duck: Execute SQLGlot-verified SELECT ... LIMIT 1000 w/ timeout timer
    Duck-->>API: Grounded rows + execution latency
    API-->>U: 200 OK (Answer + Insights + SQL + Pandas + Plotly + Evidence)
```

---

## 6. Core Data Models (SQLite & Pydantic v2)

### 6.1 SQLite Tables (`v4`)
- `sessions`: `id (TEXT PK)`, `created_at`, `updated_at`, `expires_at`, `last_active_dataset_id`, `summary_text`, `token_hash` (`v4`)
- `datasets` (`v2`): `id`, `session_id`, `original_filename`, `table_name`, `file_path`, `sha256`, `row_count`, `column_count`, `file_size_bytes`, `quality_score`, `profile_json`, `missing_value_count`, `duplicate_row_count`, `processing_status`, `quality_report_json`, `normalization_notes_json`, `suggested_questions_json`, `created_at`
- `dataset_relationships` (`v2`): `id`, `session_id`, `left_dataset_id`, `left_column`, `right_dataset_id`, `right_column`, `cardinality`, `match_ratio`, `confidence_score`, `evidence_json`, `join_risks_json`, `confirmed (BOOL)`, `created_at`
- `messages`: `id (TEXT PK)`, `session_id (FK)`, `role (user|assistant)`, `content`, `response_json`, `created_at`
- `analysis_runs` (`v3`): `id`, `session_id`, `message_id`, `intent`, `status`, `sql_text`, `pandas_code`, `provider`, `model`, `execution_ms`, `retry_count`, `dataset_ids_json`, `stage_timings_json`, `token_usage_json`, `warnings_json`, `response_json`, `invalidated`, `created_at`
- `query_cache` (`v4`): `cache_key (TEXT PK)`, `session_id (FK)`, `dataset_hashes`, `normalized_sql`, `result_json`, `created_at`, `expires_at`, `byte_size`, `last_accessed_at`
- `dashboards` (`v4`): `id (TEXT PK)`, `session_id (FK)`, `title`, `dataset_ids_json`, `filters_json`, `dataset_fingerprint`, `dashboard_json`, `invalidated`, `generated_at`, `updated_at`
- `reports` (`v4`): `id (TEXT PK)`, `session_id (FK)`, `title`, `format`, `safe_filename`, `file_path`, `dataset_ids_json`, `analysis_ids_json`, `sections_json`, `preview_json`, `markdown_preview`, `size_bytes`, `row_count`, `chart_count`, `generation_ms`, `created_at`, `expires_at`

### 6.2 Core Pydantic v2 Response Schemas
- `DatasetSummary`, `ColumnProfileDetail`, `DataQualityReport`, `RelationshipSchema`
- `AnalyticalPlan`, `SQLGenerationOutput`, `GroundedNarrativeOutput`, `ExecutionMetaSchema`, `ProviderStatusResponse`
- `AnalyticalEvidence`: `datasets_used`, `columns_used`, `filters_applied`, `calculations`, `grouping_dimensions`, `validated_sql`, `methodology`, `truncated`, `row_count_analyzed`, `assumptions`, `limitations`
- `PlotlyChartSpec`: `chart_type (bar|line|pie|scatter|histogram|box)`, `title`, `subtitle`, `data`, `layout`, `source_columns`, `point_count`
- `AnomalyFinding` & `AnomalyDetectResponse`: `row_index`, `record_id`, `dataset_id`, `table_name`, `column_name`, `feature_set`, `observed_value`, `expected_range`, `score`, `method (iqr|mad|isolation_forest)`, `threshold`, `severity (low|medium|high)`, `explanation`, `row_context`
- `ChatAnalysisResponse`: `message_id`, `analysis_id`, `session_id`, `intent`, `answer`, `insights`, `table_columns`, `table_rows`, `row_count_total`, `truncated`, `sql`, `pandas_code`, `charts`, `anomalies`, `evidence`, `warnings`, `follow_up_suggestions`, `execution_meta`, `invalidated`

---

## 7. Technology Decisions & Justifications

| Layer | Choice | Justification |
|---|---|---|
| **Backend API** | Python 3.12 + FastAPI + Pydantic v2 | Async/typed REST API, automatic OpenAPI docs, strict Pydantic v2 validation, modern lifespan hooks. |
| **Analytical Engine** | DuckDB + SQLGlot + Pandas + NumPy | DuckDB offers fast vectorized SQL over local tabular data without external DB servers; SQLGlot enables pre-execution AST parsing and allowlisting; Pandas/NumPy power profiling & stats. |
| **ML / Anomaly Detection** | Scikit-learn (`IsolationForest`) + Robust Stats (IQR / MAD) | Industry-standard interpretable outlier detection combining univariate robust statistics with multivariate isolation scoring. |
| **Agent Orchestration** | LangGraph (`StateGraph`) | Explicit stateful, bounded multi-stage orchestration with deterministic retry edges and inspectable state transitions. |
| **LLM Abstraction** | Custom `LLMProvider` (`google-genai`, `openai`, `httpx` for Ollama) | Eliminates brittle vendor lock-in and heavy third-party wrapper bloat while supporting structured JSON outputs, tool calling, and deterministic test mocking. |
| **Metadata Persistence** | SQLite (stdlib `sqlite3`) | Zero-infrastructure, ACID-compliant persistence for sessions, metadata, conversation history, and query cache. |
| **Frontend** | React + TypeScript + Vite + Tailwind + shadcn/ui + Lucide | Fast, type-safe component development with accessible primitives and responsive desktop-first dark/light theming. |
| **Charting** | Plotly.js (`plotly.js-dist-min` wrapped directly) | Rich interactive Bar, Line, Pie, Scatter charts with zoom/hover/PNG export; direct wrapping avoids legacy `react-plotly.js` peer-dependency conflicts. |
| **Testing & CI** | Pytest + Vitest + GitHub Actions + Docker Compose | Reproducible local and CI quality gates across backend security/analytics and frontend workflows. |
