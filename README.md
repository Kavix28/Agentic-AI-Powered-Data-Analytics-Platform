# DataLens AI

**Turn Raw Data into Actionable Intelligence.**

An enterprise-oriented, AI-powered Data Analyst workspace built with **FastAPI**, **DuckDB**, **SQLGlot**, **LangGraph**, **React**, **TypeScript**, **Tailwind CSS**, and **Plotly.js**. Users can upload one or more CSV datasets, inspect inferred schemas and data quality, ask natural-language analytical questions backed by real SQL computations, explore interactive Plotly visualizations, investigate explainable statistical anomalies, generate automatic dashboards and multi-format reports, and export reproducible evidence.

> **Repository:** https://github.com/Kavix28/Agentic-AI-Powered-Data-Analytics-Platform
> **Demo Video (28s):** [Watch / Download `datalens-ai-demo.mp4` (Release v1.0.0)](https://github.com/Kavix28/Agentic-AI-Powered-Data-Analytics-Platform/releases/download/v1.0.0/datalens-ai-demo.mp4) • [Implementation Notes](docs/IMPLEMENTATION_NOTES.md)
>
> **Delivery Status:** Phase 6, 6.1 & Final Release Complete — **`112/112` Backend Pytest (`89%` line coverage, `0` `pip-audit` CVEs across `83` packages)** • **`23/23` Frontend Vitest (`0` `npm audit` CVEs across `396` packages)** • **Standalone Eval (`16/16` offline mock, `18/18` across 3x host Ollama + `6/6` containerized live Ollama `qwen3.5:4b`)** • **Verified Docker Compose Build, Healthy Containers, `16/16` Nginx Proxy Smoke, Named-Volume Persistence & Live Browser E2E** • **GitHub Actions CI (`.github/workflows/ci.yml`)**.

---

## Key Features & Workbenches

- **Multi-CSV Upload & Profiling:** Streamed CSV upload (UTF-8 / UTF-8 BOM / printable Latin-1), size/row/column bounds, binary & duplicate SHA-256 rejection, deterministic identifier sanitization, leading-zero preservation (`VARCHAR`), ambiguous date protection, descriptive statistics, and suggested starter questions.
- **Grounded AI Analyst (10-Stage LangGraph):** Translates natural-language questions into schema-aware DuckDB SQL via `MetricResolver` (supporting generalized business concepts such as *underperformance* via negative cumulative profit across arbitrary schemas), validates every query through SQLGlot AST allowlists, executes inside locked ephemeral `:memory:` DuckDB, builds display-only Pandas references, selects Plotly specs, audits comparative/numerical prose claims (`verify_narrative_grounding`) with deterministic time-series fallback, and persists bounded session memory in SQLite.
- **Interactive Visualizations:** Lazy-loaded Plotly **Bar**, **Line**, **Pie**, **Scatter**, **Histogram**, and **Box** plots with dark/light theme synchronization, fullscreen expansion, and PNG export.
- **Automatic Dashboard Workbench & Forecasting:** Schema-aware KPI cards, additive vs non-additive metric classification, server-validated date/category filters, widget SQL traceability, dataset mutation invalidation, and classical time-series forecasting (`Naive` vs `Holt Linear Exponential Smoothing` with chronological holdout MAE/RMSE).
- **Anomaly Workbench:** Runs IQR, MAD Modified Z-Score, and seeded `IsolationForest(random_state=42)` detection with exact `(dataset_id, row_index)` record deduplication, per-method summaries, explanations, and formula-safe CSV export.
- **Data Quality & Multi-File Relationships:** Session-wide & cross-dataset referential integrity diagnostics, transparent quality scoring, lightweight SVG join topology explorer, bounded read-only join previews with row-multiplication warnings, and explicit relationship confirmation.
- **Report Compilation & Query Caching:** Confined ReportLab + headless Matplotlib **PDF**, **Markdown**, CSP-hardened **HTML**, and formula-safe **CSV** exports, plus session-scoped SQLite TTL/LRU analytical caching.

---

## Production System Architecture

### 1. Component & Docker Deployment Architecture

```mermaid
flowchart TB
    Browser["Browser (React 19 + TypeScript + Plotly.js)"] -->|"HTTP :3000 (/, /api/*, X-Session-Token)"| Nginx

    subgraph DockerBoundary["Docker Compose Boundary (datalens-net)"]
        Nginx["Unprivileged Nginx Reverse Proxy (:8080, /assets + /api/*)"] -->|"/api/* + X-Request-ID"| API["FastAPI API Layer (:8000, 1 Worker)"]
        API --> Auth["Session Auth Guard (X-Session-ID + SHA-256 X-Session-Token)"]
        Auth --> Work["Pandas Profiling + Anomaly Detector + Statistical Forecasting"]
        Auth --> Reports["ReportLab + Matplotlib PDF/MD/HTML/CSV Exports"]
        Auth --> LG["10-Stage LangGraph + MetricResolver + Grounding Auditor"]
        LG --> LLM["LLMProvider Abstraction (Ollama | Gemini | OpenAI | Mock)"]
        LG --> SQLVal["SQLGlot AST Allowlist Validator"] --> Duck["Ephemeral Locked :memory: DuckDB Engine"]
        API --> SQLite[("SQLite v4 Metadata & TTL/LRU Cache (/app/data)")]
        API --> FS[("Persistent Session CSV Uploads & Reports (/app/data/uploads)")]
        Duck --> FS
    end

    LLM -.->|"host.docker.internal:11434 or profile: ollama"| OllamaHost["Host / Container Ollama (:11434)"]
```

### 2. Grounded Analytical Query Sequence

```mermaid
sequenceDiagram
    participant U as Browser / Nginx Proxy
    participant API as FastAPI Chat Route
    participant LG as LangGraph + MetricResolver
    participant SQLG as SQLGlot AST Validator
    participant Duck as Locked :memory: DuckDB
    participant Grnd as Comparative & Numeric Auditor

    U->>API: POST /api/v1/sessions/{id}/chat (X-Session-ID + X-Session-Token)
    API->>LG: Load session schemas, confirmed joins & recent SQL context
    LG->>SQLG: Validate LLM SQL against session tables & allowlisted AST nodes
    SQLG-->>LG: Normalized SQL (LIMIT capped <= 1000)
    LG->>Duck: Load active session tables -> lock_configuration=true -> execute w/ timeout
    Duck-->>LG: Verified result rows & latency
    LG->>Grnd: Audit prose numbers, entity bindings, comparative extrema & truncation scope
    Grnd-->>LG: Verified prose or deterministic time-series fallback summary
    LG-->>U: Answer + Insights + Chart + Table + SQL + Pandas + AnalyticalEvidence
```

---

## Runtime Prerequisites

| Tool | Required Version | Notes |
|---|---|---|
| **Python** | **3.12** (tested `3.12.10`) | Backend virtual environment at `backend/.venv` |
| **Node.js** | **24 LTS** (`^24.0.0` in `.nvmrc` & `frontend/package.json`) | **Required for Vitest/JSDOM compatibility.** Node.js v26 enables `globalThis.localStorage` without `--localstorage-file`, causing JSDOM sync to expose `window.localStorage` as `undefined`. |
| **Docker & Compose** | Docker Engine `29.9.2` / Compose `v5.6.1` | Tested on Docker Desktop `4.98.0` (`WSL 2` backend). Note: per-user Windows installs place `Docker Desktop.exe` under `%LOCALAPPDATA%\Programs\DockerDesktop\` rather than `C:\Program Files\Docker\`. |
| **Git** | `2.x+` | Version control |

If a system runs Node.js v26 globally without `nvm-windows` / `fnm` / `Volta`, `scripts/setup.ps1` provisions a SHA-256-verified portable **Node.js v24.24.0 LTS** distribution under `.tools/node-v24/` (gitignored) without altering global `PATH`.

---

## Quick Start 1: Docker Compose Deployment

DataLens AI ships with a production multi-container stack (`docker-compose.yml`):
- **`frontend` (`frontend/Dockerfile` + `nginx/nginx.conf`):** Multi-stage Node 24 Vite build served via unprivileged Nginx (`:8080`, mapped to host `FRONTEND_PORT`, default `3000`) with `/api/` reverse proxy, SPA fallback, sanitized `$uri` logs (no token logging), CSP, and upload size limits matching the backend (`30m` Nginx / `25MB` FastAPI).
- **`backend` (`backend/Dockerfile`):** Hardened non-root `python:3.12-slim` image running Uvicorn (`--workers 1 --no-access-log`) with `curl`, DejaVu fonts for ReportLab/Matplotlib PDF generation, `/app/data` named volume persistence, and `/api/v1/ready` healthcheck.

### 1. Default Stack (Host Ollama on Windows / macOS / Linux)

Ensure Ollama is running on the host (with `OLLAMA_MODEL=qwen3.5:4b` pulled, e.g. `ollama pull qwen3.5:4b`). `docker-compose.yml` configures `OLLAMA_BASE_URL=http://host.docker.internal:11434` and `extra_hosts: host.docker.internal:host-gateway`.

```powershell
# Clone, prepare environment template, and boot Docker Compose
git clone https://github.com/Kavix28/Agentic-AI-Powered-Data-Analytics-Platform.git
cd Agentic-AI-Powered-Data-Analytics-Platform
Copy-Item .env.example .env

# Pull and run Ollama model on host (optional for local AI inference)
ollama pull qwen3.5:4b
ollama serve

# Production defaults: APP_ENV=production, REQUIRE_SESSION_TOKEN=true, port 3000
docker compose up -d --build
```

Open **`http://localhost:3000`**, click **Try sample data** (or upload CSVs in **Datasets**), run **AI Analyst** / **Overview**, and verify **eval/run_eval.py** (`--base-url http://localhost:3000 --mode live --provider ollama --model qwen3.5:4b`) if running live benchmarks.

> **Host Ollama Bind, `.env` Precedence & Security Note:** On Docker Desktop Windows, `http://host.docker.internal:11434` resolves cleanly via the internal gateway (`192.168.65.254`) to host Ollama even while Ollama binds safely to loopback `127.0.0.1:11434` (`ollama serve`)—do **not** expose port `11434` publicly. Note also that Docker Compose interpolates a root `.env` file automatically: if your local `.env` sets `OLLAMA_BASE_URL=http://localhost:11434` or `CORS_ORIGINS=["http://localhost:5173"]` for host scripts, pass a dedicated Docker `--env-file` (or override `OLLAMA_BASE_URL=http://host.docker.internal:11434` and `CORS_ORIGINS=["http://localhost:3000"]`) so the container does not inherit `localhost` as its own loopback address. On Linux hosts without Docker Desktop forwarding, configure Ollama on the host Docker bridge interface strictly behind a host firewall.

> **Single-Worker Deployment Assumption:** `backend/Dockerfile` launches Uvicorn with `--workers 1`. This is intentional: SQLite metadata writes (`WAL`), in-process `CacheService` hit counters, and `threading.Timer`-based DuckDB query interrupts assume single-worker synchronization without cross-process memory drift or write lock contention.

### 2. Optional Containerized Ollama Profile

```bash
docker compose --profile ollama up -d --build
```

### 3. Deterministic Offline / CI Mock Mode (No LLM Credentials Needed)

Because `APP_ENV=production` strictly blocks `LLM_ALLOW_MOCK_PROVIDER=true`, run mock demonstrations explicitly in `test` or `development` environment while keeping `REQUIRE_SESSION_TOKEN=true`:

```bash
APP_ENV=test REQUIRE_SESSION_TOKEN=true LLM_PROVIDER=mock LLM_ALLOW_MOCK_PROVIDER=true CORS_ORIGINS='["http://localhost:3000"]' docker compose up -d --build --wait
python scripts/docker_smoke_test.py --base-url http://127.0.0.1:3000 --expect-chat
```

### 4. Persistent Volume Lifecycle Check

- Stop/restart keeping uploaded datasets & SQLite DB: `docker compose down && docker compose up -d`
- Full teardown removing volumes: `docker compose down -v`

---

## Quick Start 2: Local Development

### Windows PowerShell (Tested Environment)

```powershell
# 1. Provision .env (if missing), backend\.venv, portable Node v24.24.0 LTS, and npm packages
.\scripts\setup.ps1

# 2. Terminal 1 — FastAPI API (http://127.0.0.1:8000, Swagger at /docs)
.\scripts\start-backend.ps1

# 3. Terminal 2 — Vite Dev Server (http://localhost:5173 -> proxies /api to :8000)
.\scripts\start-frontend.ps1

# 4. Run Full Verification Suite (Ruff + Pytest + ESLint + tsc + Vitest + Vite build)
.\scripts\test.ps1
```

### Linux / macOS Compatible Shell Commands (Standard POSIX Equivalent — Untested Locally on Linux/macOS)

```bash
cp -n .env.example .env
python3.12 -m venv backend/.venv && source backend/.venv/bin/activate
pip install -r backend/requirements.txt
(cd backend && uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload) &
(cd frontend && npm ci && npm run dev)
```

For local Ollama, install Ollama, start `ollama serve`, pull a model (`ollama pull qwen3.5:4b`), and set `LLM_PROVIDER=ollama`, `OLLAMA_BASE_URL=http://localhost:11434`, and `OLLAMA_MODEL=qwen3.5:4b` in `.env`. Configure `.env` (never committed) from `.env.example` for `gemini`, `openai`, or `ollama`. Leave `LLM_SEND_SAMPLE_VALUES=false` (default) to keep raw dataset rows off cloud LLM requests. The backend starts cleanly even without LLM keys; LLM endpoints return structured `503 LLM_PROVIDER_NOT_CONFIGURED` until configured.

---

## Standalone Evaluation Framework (`eval/`)

`eval/run_eval.py` evaluates real API endpoints against independently calculated CSV ground truth (`eval/ground_truth.py`, zero `app` imports) across **16 benchmarks** in 4 categories (`assignment`, `analytical`, `security`, `infrastructure`):

```powershell
# Deterministic offline evaluation (16 cases, no API keys or external downloads required)
.\backend\.venv\Scripts\python.exe eval/run_eval.py --mode offline --strict --output-dir eval/results

# Live local Ollama evaluation (3 repetitions across EX-01..EX-06)
.\backend\.venv\Scripts\python.exe eval/run_eval.py --mode live --provider ollama --model qwen3.5:4b --category assignment --repeat 3 --timeout 120 --output-dir eval/results
```

| Mode / Suite | Sample Size | Strict End-to-End Pass | Latency Mean / Median / P95 / Max | Verified Key Checks |
|---|---|---|---|---|
| **Offline Deterministic (`mock`)** | `16` cases (1 run) | **`16 / 16` (`100.0%`)** | `134.43` / `109.25` / `336.19` / `404.49 ms` | `EX-01`–`EX-06`, generalized `clinic_services`, CSV prompt injection, malicious SQL blocking, cross-session & token enforcement, quality, dashboard + cache invalidation, PDF/CSV/MD/HTML exports |
| **Live Ollama (`qwen3.5:4b`, In-Process)** | `18` obs (`6` benchmarks × `3` runs) | **`18 / 18` (`100.0%`)** | `13,427.30` / `14,745.05` / `19,195.94` / `20,746.79 ms` | `3/3` pass on `EX-01` (North `215956.2`), `EX-02` (12 months, `2025-11` peak / `2025-02` min, zero January misclassification), `EX-03` (`P007 -2719.0`, `P008 -27.9`), `EX-04` (Top 5), `EX-05` (exact SQL), `EX-06` (`ORD-1157`/`ORD-1158`, recall `1.0`) |
| **Live Ollama (`qwen3.5:4b`, Docker `:3000`)** | `6` obs (`EX-01`–`EX-06`, 1 run) | **`6 / 6` (`100.0%`)** | `20,151.72` / `22,085.86` / `26,049.44` / `27,272.16 ms` | End-to-end HTTP via Nginx -> FastAPI container -> `host.docker.internal:11434`; all 6 ground-truth checks passed (`EX-02` `jan_misclaimed_low=False`, `EX-06` `ORD-1157`/`ORD-1158`) |

> **Evaluation Scope Note:** These controlled benchmark runs verify functional correctness, comparative grounding, and security rejection rather than production-scale load throughput. `GeminiProvider` and `OpenAIProvider` are adapter-verified via mocked SDK tests cleanly, while live cloud API calls await user-supplied keys.

---

## CI Workflow (`.github/workflows/ci.yml`)

Runs automatically on pushes and pull requests to `main` under minimal `permissions: contents: read`:
1. **`backend`:** Python `3.12`, Ruff lint & format check, `pytest --cov=app`, and `eval/run_eval.py --mode offline --strict` (with sanitized artifact upload).
2. **`frontend`:** Node `24 LTS` (`.nvmrc`), `npm ci`, ESLint, `tsc -b --noEmit`, Vitest, and Vite production build.
3. **`docker`:** `docker compose config -q`, builds images, starts Compose in CI mock mode (`REQUIRE_SESSION_TOKEN=true`), runs `scripts/docker_smoke_test.py` across all 16 reverse-proxy assertions, and cleans up volumes (`docker compose down -v`).

---

## API Overview & Security Controls

### Core Endpoints (`/api/v1`)
- **System:** `GET /health`, `GET /ready`, `GET /providers/status`, interactive Swagger at `/docs`
- **Sessions:** `POST /sessions` (returns `sess_<32-hex>` + secret `sec_<48-hex>` `access_token`), `GET /sessions/{session_id}`, `DELETE /sessions/{session_id}`
- **Datasets:** `POST /sessions/{session_id}/datasets` (`partial_success`), `GET /datasets`, `GET /{dataset_id}`, `/preview`, `/schema`, `/profile`, `/quality`, `DELETE`
- **Quality & Relationships:** `GET /quality`, `GET /relationships`, `POST .../detect`, `POST` (confirm), `POST .../{relationship_id}/preview`, `DELETE`
- **Dashboards & Forecasting:** `POST /dashboards/generate`, `GET`, `POST .../{dashboard_id}/refresh`, `GET .../widgets/{widget_id}`, `DELETE`, `POST /forecast`
- **SQL, Cache & Reports:** `POST /analysis/sql/validate`, `POST /analysis/sql/execute`, `GET .../cache/stats`, `DELETE .../cache`, `POST /reports`, `GET /reports/{report_id}/download`, `DELETE`
- **AI Analyst & Anomalies:** `POST /chat`, `GET /messages`, `GET /analysis/{analysis_id}`, `POST /anomalies/detect`

### Defense-in-Depth Security Summary
- **Production Configuration Guard (`config.py`):** `REQUIRE_SESSION_TOKEN=true` is enabled by default. When `APP_ENV=production`, `Settings` rejects startup if `REQUIRE_SESSION_TOKEN=false`, `LLM_ALLOW_MOCK_PROVIDER=true`, `LLM_PROVIDER=mock`, or wildcard `CORS_ORIGINS` (`*`) are configured.
- **Zero Arbitrary Python Execution:** `eval`, `exec`, subprocesses, and Python REPL tools never exist; generated Pandas code is display-only.
- **SQLGlot AST Allowlist + Locked DuckDB:** Single `SELECT`/`UNION` statements only, verified recursive CTE/subquery table scoping, anti-Cartesian join checks, `LIMIT` caps, `enable_external_access=false`, extensions disabled, `lock_configuration=true`, memory/thread bounds, and interrupt timeouts.
- **Privacy, Secrets & Frontend Hygiene:** Raw CSV rows stay off cloud prompts by default (`LLM_SEND_SAMPLE_VALUES=false`), secrets and session credentials are redacted in structured JSON logs and stripped from Nginx logs/eval outputs, Markdown blocks raw HTML/`javascript:` links, CSV/TSV exports neutralize formula prefixes (`=`, `+`, `-`, `@`), and session credentials stay solely in `sessionStorage`.

---

## Screenshots (Live Microsoft Edge Chromium Session)

| View | Preview |
|---|---|
| **Automatic Dashboard (Dark Theme + KPIs + Insights)** | ![Dashboard Dark](docs/screenshots/dashboard-dark.png) |
| **Automatic Dashboard (Light Theme + KPIs + Insights)** | ![Dashboard Light](docs/screenshots/dashboard-light.png) |
| **AI Analyst (`EX-03` Live Underperformance + SQL)** | ![AI Analyst Dark](docs/screenshots/analyst-dark.png) |
| **Plotly Bar Chart, Result Table & Analytical Evidence** | ![Plotly Chart and Evidence](docs/screenshots/chart-and-evidence.png) |
| **Multi-File SVG Relationship Explorer & Join Preview** | ![Relationships Explorer](docs/screenshots/relationships.png) |
| **Anomaly Workbench (Deduplicated Records & Sensitivity)** | ![Anomaly Workbench](docs/screenshots/anomaly-workbench.png) |
| **Data Quality & Cross-Dataset Referential Integrity** | ![Data Quality](docs/screenshots/data-quality.png) |
| **Analytical Reports Builder & Live Preview (PDF/MD/HTML/CSV)** | ![Reports Workbench](docs/screenshots/reports.png) |
| **Deterministic Time-Series Forecasting & Holdout Intervals** | ![Time-Series Forecasting](docs/screenshots/forecasting.png) |
| **Responsive Mobile Layout (`390×844`)** | ![Mobile View](docs/screenshots/mobile-view.png) |

---

## Demo Video & Release

- **Direct MP4 (`1280×720`, `30 FPS`, `28.03s`):** https://github.com/Kavix28/Agentic-AI-Powered-Data-Analytics-Platform/releases/download/v1.0.0/datalens-ai-demo.mp4
- **GitHub Release (`v1.0.0`):** https://github.com/Kavix28/Agentic-AI-Powered-Data-Analytics-Platform/releases/tag/v1.0.0
- **Coverage & Transparency Note:** Recorded live against the containerized Docker Compose production stack (`http://localhost:3000`, Ollama `qwen3.5:4b`) walking through branding/workspace, multi-CSV sample upload & schema inference, grounded NLQ + Plotly charts (`EX-01`–`EX-03`), expanded DuckDB SQL + display Pandas + evidence, automatic KPI dashboard, deduplicated anomaly detection, and verified PDF report download. Silent LLM waiting spans (`14.3s` actual live `qwen3.5:4b` inference wait on `EX-01`) were transparently trimmed and labeled on screen to fit the 10–30 second submission window without misrepresenting real inference latency.

---

## Assumptions, Implementation Notes & Known Limitations

For a recruiter-focused architectural and verification summary, see [Implementation Notes](docs/IMPLEMENTATION_NOTES.md).

1. **Workspace Authentication Model:** Per `assignment.pdf`, multi-user RBAC login is optional; isolation uses server-generated `sess_<32-hex>` IDs verified with SHA-256 hashed `X-Session-Token` headers (`sec_<48-hex>`).
2. **In-Process DuckDB & Pandas Bounds:** DuckDB runs in-process inside the backend container bounded by `lock_configuration=true`, `enable_external_access=false`, `memory_limit`, `threads`, and interrupt timers rather than per-query OS containers. Generated Pandas snippets are display-only; arbitrary LLM-generated Python is never executed.
3. **LLM Mode Boundaries & CI Scope:** `MockLLMProvider` (`APP_ENV=test` / explicit opt-in) provides deterministic offline verification (`16/16`), while live end-to-end inference was verified with local Ollama `qwen3.5:4b` (`18/18` host, `6/6` containerized). Google Gemini and OpenAI adapters passed mocked unit tests and await user-supplied keys for live execution. GitHub Actions CI ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) verifies `backend`, `frontend`, and Linux Docker Compose smoke checks on pushes and PRs to `main`.
4. **LLM Variability:** While `verify_narrative_grounding` catches numerical, entity-value, scale, negative-sign, truncation, and comparative month-alias mismatches and swaps in deterministic summaries when triggered, small local models can still vary in SQL phrasing and analytical outputs should not be assumed universally error-free; validated SQL, filters, and data tables remain inspectable on every response.

---

## Author

- **Kavyansh Kapoor** — GitHub: [@Kavix28](https://github.com/Kavix28)

---

## Troubleshooting

- **Docker executable not found in `C:\Program Files\Docker\` or daemon unavailable (`//./pipe/dockerDesktopLinuxEngine`):** Check per-user installations under `%LOCALAPPDATA%\Programs\DockerDesktop\Docker Desktop.exe` (via `Get-Command docker`), ensure WSL 2 (`wsl --status`) is enabled, and start Docker Desktop before running `docker compose build` or `up`. Note that restricted automation sandboxes may also block named-pipe access even when Docker Desktop is healthy on the host.
- **Port conflicts (`:3000`, `:8000`, `:5173`):** Override `FRONTEND_PORT=3080 docker compose up` (updating `CORS_ORIGINS` accordingly) or stop conflicting local processes binding `:8000` / `:5173`.
- **`Vitest localStorage` errors on Node 26:** Ensure Node.js `24 LTS` is used (`.tools/node-v24/` via `scripts/*.ps1` or `nvm use 24`).
- **Docker backend cannot reach host Ollama:** Confirm `ollama serve` is actively running on the host (`ollama list`) and `OLLAMA_BASE_URL=http://host.docker.internal:11434` is passed into Compose without being shadowed by a local `.env` `http://localhost:11434` setting. On Linux, ensure the host firewall permits container subnet access to port `11434`.
- **Ollama model not installed or context-length errors:** Run `ollama pull qwen3.5:4b` (matching `OLLAMA_MODEL`) and increase `LLM_TIMEOUT_SECONDS=60` / Ollama context (`num_ctx=8192` is applied automatically by `OllamaProvider`).
- **`503 LLM_PROVIDER_NOT_CONFIGURED` or `401 INVALID_SESSION_CREDENTIAL`:** Verify `.env` sets the selected provider's API key/model (or `ollama` + `OLLAMA_MODEL`), and ensure API callers pass both `X-Session-ID` and `X-Session-Token` returned by `POST /api/v1/sessions`.
- **File permission or Matplotlib/ReportLab issues inside Linux containers:** `backend/Dockerfile` configures non-root `appuser` ownership on `/app/data/uploads` and `/tmp/matplotlib` with `MPLCONFIGDIR=/tmp/matplotlib` and `fonts-dejavu-core`. Avoid bind-mounting host folders over `/app/data` with root-only permissions.
- **Database schema migration issues:** SQLite applies non-destructive forward migrations up to `v4` (`sqlite_db.py`). Keep single-worker `--workers 1` in Uvicorn; if upgrading from an incompatible test database, remove only disposable dev DB files (`backend/data/*.db`).
- **`APP_ENV=production` startup error:** Production mode intentionally refuses `REQUIRE_SESSION_TOKEN=false`, `LLM_ALLOW_MOCK_PROVIDER=true`, `LLM_PROVIDER=mock`, and `CORS_ORIGINS=["*"]`. Set explicit origins and real provider configuration or switch `APP_ENV=development` for local mock testing.
