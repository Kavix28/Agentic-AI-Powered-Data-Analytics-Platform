# DataLens AI — Testing & Evaluation Strategy

## 1. Testing Objectives

1. Prove **analytical correctness** against deterministic datasets with mathematically known answers (including all 6 official `assignment.pdf` Example Questions).
2. Prove **security boundaries** fail closed against malicious SQL, unauthorized table access, malformed CSV uploads, and cross-session access attempts.
3. Prove **resilience** under LLM provider failures (timeouts, malformed JSON, retry exhaustion) without crashing or fabricating data.
4. Prove **frontend critical workflows** render real data, interactive Plotly charts, evidence panels, theme switching, and error/empty states cleanly.

---

## 2. Deterministic Sample Datasets (`sample_data/`)

Generated deterministically via pure Python stdlib (`random.Random(42)` in `scripts/generate_sample_data.py`), independent of DuckDB, SQLGlot, and Pandas:

1. **`sample_data/sales.csv`** (158 rows across 2025-01 to 2025-12, 4 regions, 8 products, 15 customers):
   - Exact known top region (`North`: `$215,956.20` across 85 orders, `EX-01`).
   - Exact known 12-month revenue trend (`EX-02`).
   - Exact underperforming products (`P007` at `-$2,719.00` profit, `P008` at `-$27.90` profit, `EX-03`).
   - Exact top 5 customers (`C001`, `C004`, `C007`, `C002`, `C010`, `EX-04`).
   - Injected anomalies (`ORD-1157` bulk revenue `$54,720.00`; `ORD-1158` deep negative profit `-$2,235.00`, `EX-06`).
2. **`sample_data/customers.csv`** (15 rows, joinable on `customer_id`).
3. **`sample_data/products.csv`** (8 rows, joinable on `product_id`).
4. **`sample_data/sales_with_quality_issues.csv`** (32 rows with deliberate missing values, 2 duplicate rows, constant column `currency`, leading-zero `postal_code`, mixed-type `quantity_raw`, ambiguous slash `legacy_date`, all-null `empty_notes`, and far-future `expected_ship_date`).
5. **`sample_data/eval_ground_truth.json`** — Independently calculated expected metrics for `EX-01`..`EX-06`.

---

## 3. Backend Test Suite (`backend/tests/` via Pytest)

All automated unit and integration tests run offline without external LLM credentials:

| Test File | Coverage & Assertions |
|---|---|
| `test_config_and_logging.py` | Config defaults without LLM keys, limits validation, JSON secret & `sess_*` redaction, `uvicorn.access` unredacted handler disabled. |
| `test_database.py` | SQLite initialization, schema versioning (`v4`), non-destructive v1->v2->v3->v4 migration (`dashboards`, `reports`, `token_hash`, `query_cache` TTL/LRU columns), rollback, cascade delete. |
| `test_health_and_sessions.py` | `/health`, `/ready`, CSPRNG `sess_<32-hex>` + `sec_<48-hex>` lifecycle, invalid credential & cross-session (`403`) rejection, expiry cleanup, `FileStore` path confinement. |
| `test_csv_ingestion.py` | Single/multi-CSV uploads, UTF-8 BOM, quoted commas, duplicate headers, SQL keyword headers, partial-success uploads, empty/binary/malformed/oversized/duplicate-SHA rejections, traversal filenames, failed upload cleanup. |
| `test_schema_and_profiling.py` | Numeric, boolean, date, datetime, mixed, unknown types; leading-zero preservation; ambiguous date protection; descriptive stats; all 10 data quality checks; strict JSON serialization (`allow_nan=False`). |
| `test_sql_validator.py` | Valid `SELECT`/aggregations/CTEs/subqueries/joins/windows; rejection of `;`, unauthorized/nested/CTE tables, `WITH RECURSIVE`, `read_csv*`, `glob`, `http_get`, `getenv`, DDL/DML, `COPY`/`ATTACH`/`INSTALL`/`LOAD`/`PRAGMA`/`SET`, `information_schema`/`duckdb_tables()`, `CROSS`/comma/`ON 1=1` joins, `LIMIT` capping. |
| `test_duckdb_security_and_execution.py` | Exact numeric verification vs `eval_ground_truth.json` (`EX-01`..`EX-04`, 3-way join), runtime DuckDB `lock_configuration=true` enforcement, query timeout interrupt (`504 QUERY_TIMEOUT`), result truncation, cross-session isolation. |
| `test_relationship_detection.py` | Primary/foreign keys (`customer_id`, `product_id`), `many_to_many` risk flagging on `region`, incompatible types & zero-overlap false-positive rejection. |
| `test_api_integration.py` | Full REST integration: upload, list, detail, paginated preview, schema, profile, quality, relationships CRUD, SQL validate/execute, delete cleanup, cross-session dataset probes. |
| `test_llm_providers.py` | Provider factory selection, mock provider opt-in gating (`LLM_ALLOW_MOCK_PROVIDER`), privacy modes (`cloud_metadata_only` vs `local`), secret redaction, strict structured validation, transient retries vs immediate auth/404 failure, Gemini/OpenAI/Ollama mocked SDK error mapping. |
| `test_chart_builder.py` | Valid bar, chronologically sorted line, pie, scatter, histogram, and box Plotly specs; `NaN`/`Infinity` finite filtering; invalid column, negative pie, unordered line axis rejection; point caps. |
| `test_anomaly_detector.py` | Verification of `ORD-1157` & `ORD-1158` in `sample_data/sales.csv`, IQR fences, MAD modified Z-score & zero-MAD handling, seeded Isolation Forest reproducibility (`seed=42`), identifier exclusion, constant/small-sample skips. |
| `test_agent_and_memory.py` | All 6 benchmarks (`EX-01`..`EX-06`) against `eval_ground_truth.json`, pie/scatter generalization, follow-up SQL retrieval, SQL retry & max-retry termination, unconfirmed M2M join blocking, prompt injection & tool allowlist guards, numeric grounding detector, dataset deletion invalidation. |
| `test_chat_api_integration.py` | End-to-end `/chat`, `/messages` pagination, `/analysis/{id}`, `/anomalies/detect`, `/providers/status`, unconfigured provider `503`, upstream timeout `504`, cross-session isolation (`403`/`404`). |
| `test_metric_and_grounding.py` | Generalized `MetricResolver` on unrelated/renamed schemas (`inventory_orders`, `cloud_services`, `sensor_readings`), SQL metric alignment rejection, and strict comparative/numerical grounding checks (swapped temporal extrema across English month aliases, unsorted/tied/negative/null/gap/multi-measure series, invented numbers, wrong entity-value bindings, unsupported %, empty/truncated exaggeration, ~1000x unit/scale mismatches, negative sign omissions, deterministic fallback). |
| `test_phase5_workbenches.py` | `X-Session-Token` enforcement + log redaction, auto-dashboards on varied schemas (`employees`, `tickets`) + server-validated filters + SQLi rejection + invalidation, `(dataset_id, row_index)` anomaly deduplication, session quality & cross-dataset integrity, relationship join preview/inflation & cross-session isolation, SQLite TTL/LRU cache hits/eviction/isolation, confined PDF/HTML/CSV report security (`%PDF-`, CSP, formula neutralization, `413 REPORT_TOO_LARGE`), and time-series forecasting + insufficient-data `400`. |
| `test_production_security_and_eval.py` | Mock mode auth & SQLGlot enforcement invariants, 12-request bounded `ThreadPoolExecutor` SQLite/DuckDB/dashboard/report concurrency smoke check, and full 16-case standalone offline evaluation framework verification (`16/16` pass & secret/path sanitization). |

---

## 4. Frontend Test Suite & Live Browser Verification

- **Unit & Integration Environment (`frontend/src/**/*.test.ts[x]` via Vitest under Node.js `v24.24.0`):** `vitest`, `@testing-library/react`, `@testing-library/user-event`, `@testing-library/jest-dom`, `jsdom`, mocked `fetch` + Plotly module stub inside Vitest unit tests.
- **Implemented Test Files (23 tests across 7 suites):**
  1. `src/App.test.tsx` (5 tests) — Initial workspace session creation & restoration, navigation drawer/sidebar routing, theme persistence (`light`/`dark`), backend failure recovery banner, and loading/error states.
  2. `src/services/api.test.ts` (4 tests) — Session ID & `X-Session-Token` header attachment, structured error parsing (`ApiClientError`), and Phase 2–5 endpoint wrappers (`dashboards`, `cache`, `reports` blob download).
  3. `src/components/upload/CsvDropzone.test.tsx` (2 tests) — Multi-CSV queue validation (unsupported extension & size limits) and partial-success upload rendering (`uploaded[]` + `failed[]`).
  4. `src/pages/DatasetsPage.test.tsx` (1 test) — Registered datasets inventory, paginated Preview, Schema identifier mapping, Statistics summary, Data Quality findings, and Relationship risk confirmation/deletion.
  5. `src/pages/AnalystPage.test.tsx` (2 tests) — Empty conversation state, question submission & draft preservation on recoverable failures, duplicate-send lock, lazy Plotly rendering, SQL/Pandas code panels, analytical evidence display, invalidated run warnings, and follow-up suggestions.
  6. `src/pages/Phase5Workbenches.test.tsx` (6 tests) — Overview dashboard generation, filter refresh & forecasting; Anomalies unique-record deduplication vs total findings; Quality cross-dataset integrity & formula; SVG `RelationshipGraph` & join preview trigger; Report compilation, SafeMarkdown XSS blocking & error states; and `ExecutionDetails` `Cache Hit` badge display.
  7. `src/security/frontendSecurity.test.tsx` (3 tests) — Safe Markdown neutralization (`<script>`/`<iframe>`/`javascript:` links stripped cleanly), formula-injection escaping (`=`, `+`, `-`, `@`) on CSV/TSV export while keeping numeric cells intact, and Plotly spec sanitization.
- **Real Browser E2E Verification (Headless Microsoft Edge Chromium via `playwright-core`):**
  - **Local Dev Stack (Phase 5):** Executed against live FastAPI (`127.0.0.1:8000`) + Vite dev server (`127.0.0.1:5173`) + live local Ollama (`qwen3.5:4b`), yielding **zero console errors, zero page errors, zero HTTP 4xx/5xx failures**, plus Cold (`112 ms` DB) vs Warm Cache (`0 ms` DB) checks and unrelated `clinic_services` schema generalization.
  - **Dockerized Production Stack (Phase 6.1):** Executed directly against Nginx reverse proxy (`http://localhost:3000` serving the built multi-stage frontend + `backend` container in `APP_ENV=production`, `REQUIRE_SESSION_TOKEN=true`, `LLM_PROVIDER=ollama`, `qwen3.5:4b` via `host.docker.internal:11434`), yielding **zero console errors, zero page errors, and zero HTTP `>= 400` responses** across `"Try sample data"` upload, `Relationships` SVG view, live `EX-01` & `EX-03` analytics with SQL/Pandas/Evidence expansion, browser reload session restoration, Automatic Dashboard (dark & light themes) + Forecasting (`Holdout MAE/RMSE`), Anomalies (`20` unique / `59` findings, `ORD-1157`), Data Quality diagnostics, verified PDF (`%PDF-`) compilation & download, and `390x844` mobile layout with zero horizontal overflow.

---

## 5. Docker Deployment, Persistence & Container Eval Verification (Phase 6.1)

- **Host Docker Runtime Verified:** Docker Desktop `4.98.0` (`245422`, Engine `29.9.2`, Compose `v5.6.1`, WSL `3.0.5.0`) verified `hello-world:latest` plus full multi-stage builds of `datalensai-backend` and `datalensai-frontend`.
- **Reverse-Proxy Smoke Suite (`scripts/docker_smoke_test.py`):** **`16 / 16` assertions passed** against `http://127.0.0.1:3000` in mock mode (`APP_ENV=test`, `REQUIRE_SESSION_TOKEN=true`).
- **Live Ollama Connectivity & Benchmark Run:** Backend container reached host Ollama securely bound on `127.0.0.1:11434` via `http://host.docker.internal:11434` (`192.168.65.254`) and passed **`6 / 6` (`100.0%`)** live assignment benchmarks (`eval_live_ollama_20261217T193958Z.{json,csv,md}`, mean latency `20,151.72 ms`).
- **Named-Volume Persistence (`datalens-persist-e2e`):** Confirmed SQLite v4 WAL rows (`sessions`, `datasets`, `messages`, `analysis_runs`, `dashboards`, `reports`) and confined `%PDF-` files survive both `docker compose restart` and full container recreation (`down` -> `up -d --wait`).

---

## 5. Standalone Evaluation Framework (`eval/run_eval.py`)

A standalone evaluation CLI runnable offline against `MockLLMProvider` (zero API keys/internet) or live against Ollama, Google Gemini, or OpenAI (either in-process ASGI or `--base-url` over HTTP/Nginx):
- Uploads fixtures (`sample_data/*.csv`, `eval/fixtures/*.csv`) into isolated sessions cleaned up after execution.
- Executes **16 benchmarks** across 4 categories:
  - **Assignment (`6`):** `EX-01`..`EX-06` verified against independently computed CSV ground truth in `eval/ground_truth.py`.
  - **Analytical (`4`):** Non-retail `clinic_services` schema generalization (`AN-01`), category join (`AN-02`), metric-free clarification + zero-row handling (`AN-03`), adversarial comparative grounding audit (`AN-04`).
  - **Security (`3`):** CSV prompt-injection safety (`SEC-01`), forbidden SQL AST rejection (`SEC-02`), cross-session + `X-Session-Token` isolation (`SEC-03`).
  - **Infrastructure (`3`):** Data quality findings (`INF-01`), dashboard totals + SQLite cache invalidation (`INF-02`), PDF (`%PDF-`)/CSV/MD/HTML export compilation (`INF-03`).
- Records SQL validity/execution, numerical accuracy, semantic correctness, narrative grounding correctness, entity-value binding, ranking accuracy, chart suitability, follow-up fidelity, anomaly precision/recall, security rejection, cache hits, retries, token usage, and mean/median/P95/max latencies; emits sanitized JSON, CSV, and Markdown reports in `eval/results/`.

---

## 6. CI Pipeline (`.github/workflows/ci.yml`)

Triggered on every push and pull request to `main` with `permissions: contents: read`:
1. **Backend Job:** Python 3.12 -> `pip install` -> `ruff check app tests` & `ruff format --check app tests` -> `pytest -v --cov=app --cov-report=term-missing` -> `python eval/run_eval.py --mode offline --strict --output-dir eval/results` + artifact upload.
2. **Frontend Job:** Node 24 LTS (`.nvmrc`) -> `npm ci` -> `npm run lint` -> `npm run typecheck` -> `npm run test` (Vitest) -> `npm run build` (Vite).
3. **Docker Integration Job (`needs: [backend, frontend]`):** `docker compose config -q` -> `docker compose up -d --build --wait` (CI mock mode with `REQUIRE_SESSION_TOKEN=true`) -> `python scripts/docker_smoke_test.py --base-url http://127.0.0.1:3000 --expect-chat` -> `docker compose down -v`.
