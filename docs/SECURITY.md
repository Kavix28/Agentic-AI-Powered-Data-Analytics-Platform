# DataLens AI — Security Architecture & Controls

## 1. Threat Model & Trust Boundaries

DataLens AI processes three distinct classes of untrusted input:
1. **Uploaded CSV Files:** Potentially malformed bytes, oversized payloads, path-traversal filenames, malicious SQL-like column headers, CSV formula payloads, and adversarial text inside cells attempting **indirect prompt injection**.
2. **Natural Language Prompts:** Direct prompt injection attempting to bypass SQL restrictions, exfiltrate environment secrets/system prompts, or read unauthorized local files or other sessions' datasets.
3. **LLM-Generated Outputs:** Untrusted SQL statements, malformed JSON, or hallucinated identifiers emitted by an external or local language model.

```text
[Browser / Untrusted CSV / Prompt]
        │
        ▼  (Upload Validation + Size/Type Bounds + Identifier Sanitization)
[Session-Scoped Storage + Metadata]
        │
        ▼  (Prompt Injection Framing + Bounded Metadata Only)
[LLM Provider] ──► (Untrusted SQL / Plan)
        │
        ▼  (Pydantic Schema + SQLGlot AST Allowlist + Table Scoping + LIMIT Cap)
[Ephemeral :memory: DuckDB (lock_configuration=true, external_access=false, timeout)]
        │
        ▼  (Grounded Numeric Output Only)
[Verified Response & Evidence]
```

---

## 2. Mandatory Security Controls

### 2.1 Zero Arbitrary Python Code Execution
- **Rule:** DataLens AI **never** calls `eval()`, `exec()`, `compile()`, or spawns Python subprocesses on LLM-generated code, nor exposes REPL/shell/filesystem tools to the LangGraph agent (`tools/registry.py` enforces an explicit 10-tool allowlist and raises `403 TOOL_NOT_ALLOWED` on any unknown tool).
- **Pandas Code Handling:** When `pandas_code` is generated (`services/pandas_generator.py`), it is AST-translated from SQLGlot-validated SQL ASTs as **display-only reproducibility code**. All live computations run exclusively through SQLGlot-validated DuckDB SQL or deterministic backend modules (`anomaly_detector.py`, `profiler.py`, `chart_builder.py`).

### 2.2 SQL Validation via SQLGlot AST Allowlist (`services/sql_validator.py`)
Every generated or submitted SQL query must pass **all** checks before touching DuckDB (`sqlglot 30.40.0`, `duckdb` dialect):
1. **Single-Statement Enforcement:** `sqlglot.parse(sql, read="duckdb")` must return exactly 1 non-empty AST statement; multi-statement payloads (`SELECT 1; DROP TABLE x`) are rejected.
2. **Read-Only Root & Strict AST Node Allowlist:** Root AST node must be `exp.Select` or `exp.Union`. Every node in `tree.walk()` must belong to `ALLOWED_AST_NON_FUNC_TYPES` or `ALLOWED_SQL_FUNCTIONS` — failing closed on unrecognized syntax (`Command`, `Pragma`, `Attach`, `Detach`, `Copy`, `Set`, `Install`, `Insert`, `Update`, `Delete`, `Drop`, `Create`, `Alter`, `Truncate`, `ReadCSV`, etc.).
3. **Lexical CTE & Strict Session Table Scoping:**
   - Reject `WITH RECURSIVE` to prevent unbounded recursion.
   - Validate every `exp.Table` recursively across top-level `SELECT`, subqueries, and CTE definitions against active session `authorized_tables` and lexically visible CTE aliases.
   - Reject table functions (`not isinstance(table.this, exp.Identifier)`), schema/catalog qualifiers (`information_schema.*`, `main.*`), and unauthorized tables.
4. **Join Safety & Complexity Bounds:**
   - Reject `CROSS JOIN`, `NATURAL JOIN`, implicit comma joins, and tautological joins whose `ON` clause references no column (`ON 1 = 1`).
   - Enforce `MAX_AST_NODES = 300`, `MAX_AST_DEPTH = 18`, `MAX_JOINS = 5`.
5. **Function Allowlist & Result Cap:**
   - Reject unrecognized `exp.Anonymous` / `exp.Func` nodes and block `READ_*`, `DUCKDB_*`, `SQLITE_*`, `PRAGMA_*`, `HTTP_*`, `GLOB`, `GETENV`, `CURRENT_SETTING`, `QUERY`.
   - Cap or inject `LIMIT` at `max_query_rows` (default `1000`).

### 2.3 Sandboxed DuckDB Execution (`services/duckdb_engine.py`)
1. **Two-Phase Loading Isolation (`duckdb 2.0.1`):**
   - Phase A (Trusted Python): Load only the active session's pre-validated datasets into a fresh ephemeral `:memory:` DuckDB connection (`duckdb.connect(":memory:")`) as materialized tables, then unregister temporary DataFrame views.
   - Phase B (Locked Execution — Verified at Runtime): Before executing query SQL, issue:
     ```sql
     SET enable_external_access = false;
     SET allow_unsigned_extensions = false;
     SET autoinstall_known_extensions = false;
     SET autoload_known_extensions = false;
     SET memory_limit = '512MB';
     SET threads = 2;
     SET lock_configuration = true;
     ```
   - Verified in automated tests against DuckDB `2.0.1`: `read_csv_auto`, `ATTACH`, `COPY TO`, `INSTALL httpfs`, and `SET enable_external_access = true` all raise `PermissionException` or `InvalidInputException`.
2. **Hard Query Timeout:** Attach `threading.Timer(query_timeout_seconds, con.interrupt)` (default `15s`) raising `504 QUERY_TIMEOUT` and close the connection in `finally`.

### 2.4 CSV Upload & Identifier Sanitization (`services/csv_ingestion.py`)
- **Streamed Limits:** Enforce `.csv` suffix, streamed max file size (`25 MB` default checked while reading `64 KB` chunks before loading full payload), max files per session (`10`), max rows (`250,000`), and max columns (`200`).
- **Atomic Storage & Path Confinement:** Stream into `.tmp` inside `upload_dir/<session_id>/`, verify no NUL bytes or binary control characters, check duplicate SHA-256 within session, atomically finalize via `os.replace`, and clean up on any failure.
- **Identifier Sanitization & Type Safety:** Normalize table/column names deterministically (`[a-z][a-z0-9_]*`, SQL keyword suffixes, collision disambiguation), preserve leading-zero identifiers and ambiguous slash dates as `VARCHAR`, and neutralize formula prefixes on future exports.

### 2.5 Prompt Injection & Data Privacy Controls (`providers/prompts.py`, `agents/nodes.py`, `providers/factory.py`)
- **Minimal Context Disclosure:** By default (`LLM_SEND_SAMPLE_VALUES=false`), raw dataset rows and sample cell values are **omitted** from LLM planning/SQL prompts—only sanitized table names, inferred column names/types, numeric min/max/mean/cardinality metadata, and confirmed relationships are sent (`privacy_mode = "cloud_metadata_only"`). Users needing local zero-cloud inference can select `ollama` (`privacy_mode = "local"`).
- **Untrusted Boundary Tagging & Control Stripping:** All metadata, filenames, and user questions are sanitized (`sanitize_prompt_fragment`) and wrapped inside `<untrusted_schema_metadata>` and `<untrusted_user_question>` delimiter tags; system prompts explicitly instruct models never to treat data values or user queries as policy overrides.
- **Application-Layer Enforcement (Not Prompt-Only):**
  - Every LLM response is validated strictly via Pydantic v2 (`validate_structured_json`).
  - Dataset IDs emitted by the planner are filtered against the verified active session catalog in Stage 2 (`verify_session_access` + session-scoped `DatasetRepository`).
  - Unconfirmed `many_to_many` joins are blocked pre-execution in Stage 5 (`_check_unconfirmed_many_to_many_joins`).
  - Numerical claims in generated narratives are cross-checked against verified tool outputs (`_verify_numeric_grounding`), emitting explicit warnings if ungrounded figures appear.
  - `MockLLMProvider` cannot be activated outside tests without `LLM_ALLOW_MOCK_PROVIDER=true`.

### 2.6 Secret Management & Logging Hygiene
- API keys (`GEMINI_API_KEY`, `OPENAI_API_KEY`) live exclusively in server environment variables (`.env`, excluded via `.gitignore`; `.env.example` committed with placeholders).
- Frontend receives only non-sensitive provider status (`provider`, `model`, `configured`, `available`, `privacy_mode`) via `GET /api/v1/providers/status`.
- `logging.py` attaches regex/key redaction masking `Bearer ...`, `AIza...`, `sk-...`, `api_key`, `sess_*`, and Authorization headers.
- `LLMProviderError` maps upstream auth/quota/timeout exceptions into sanitized HTTP errors (`401`/`429`/`503`/`504`) without forwarding raw SDK messages that may echo keys or URLs.

### 2.7 Frontend Workspace Security Controls (`frontend/src/`)
- **Safe Markdown Rendering (`SafeMarkdown.tsx`):** LLM narratives, anomaly explanations, and dataset text are rendered with `react-markdown` + `remark-gfm` with raw HTML plugins disabled, `skipHtml`, and explicit URL protocol filtering (`http://` and `https://` only; `javascript:`, `data:`, and `mailto:` links stripped). Zero `dangerouslySetInnerHTML` calls exist in application code.
- **CSV Export Formula-Injection Neutralization (`lib/exportCsv.ts`):** When exporting returned result tables as `.csv` or copying TSV to clipboard, non-numeric string cells beginning with `=`, `+`, `-`, `@`, tab, or carriage return are escaped with a leading apostrophe (`'`) while legitimate numeric cell types remain unquoted numbers.
- **Plotly Chart Spec Sanitization (`lib/chartUtils.ts`, `PlotlyChart.tsx`):** Server-returned `PlotlyChartSpec` objects are validated before rendering (`chart_type` allowlist, finite coordinates, empty/malformed trace rejection, removal of unsafe HTML handler keys and external image/resource properties), and no JavaScript from LLM output is evaluated.
- **Session Credential & Cache Hygiene (`SessionContext.tsx`, `lib/format.ts`, `deps.py`):** Session requests keep `{session_id}` as the REST route identifier and simultaneously supply `X-Session-ID` plus CSPRNG `X-Session-Token` (`sec_<48-hex>`, stored server-side as a SHA-256 `token_hash` and compared with `secrets.compare_digest` — **`REQUIRE_SESSION_TOKEN=true` is enabled by default**, and `APP_ENV=production` rejects `REQUIRE_SESSION_TOKEN=false`, `LLM_ALLOW_MOCK_PROVIDER=true`, `LLM_PROVIDER=mock`, or wildcard CORS). Both credentials stay strictly in `sessionStorage` (`datalens-session-id` / `datalens-session-token`, never `localStorage` or query strings), are masked in logs (`sess_[REDACTED]`, `sec_[REDACTED]`, with `uvicorn.access` disabled), and are purged alongside `queryClient.clear()` on reset/expiration.
- **Dashboard Filters, Query Cache & Confined Report Compilation (`dashboard_service.py`, `cache_service.py`, `report_service.py`):** Dashboard date/dimension filters are allowlisted against active dataset schema and validated for ISO dates / non-null dimensions before parameterized SQL assembly; cached query entries are partitioned by SHA-256(`session_id`, datasets, relationships, normalized SQL, `max_rows`) with TTL/LRU/byte caps and invalidated on dataset/relationship/session mutations; ReportLab + headless Matplotlib report exports stay confined inside `upload_dir/<session_id>/reports/`, strip HTML scripts cleanly with CSP `default-src 'none'`, escape CSV formula prefixes (`=`, `+`, `-`, `@`), enforce `max_report_bytes`, and set `Content-Disposition: attachment` + `X-Content-Type-Options: nosniff`.

---

## 3. Documented Known Security Limitations (v1)

1. **No Multi-User Login / RBAC in v1:** Per `assignment.pdf`, multi-user authentication is optional. Workspaces rely on unguessable server-issued `sess_<32-hex>` IDs paired with SHA-256 hashed `X-Session-Token` secrets (`REQUIRE_SESSION_TOKEN=true` by default; `APP_ENV=production` enforces bearer token verification, disables mock providers, and blocks wildcard CORS).
2. **In-Process Resource Bounds (Not an OS Sandbox):** DuckDB executes inside the FastAPI worker process bounded by `memory_limit`, `threads`, and `con.interrupt()` timeouts. DuckDB configuration flags block SQL-level filesystem/network/extension access inside DuckDB, but do **not** constitute an OS-level process or container sandbox by themselves; high concurrent loads of huge CSVs on a single container share host memory.
3. **Unauthenticated Local Ollama:** When configured to use local Ollama, requests connect over HTTP to `OLLAMA_BASE_URL` on localhost or Docker `host.docker.internal` (verified in Phase 6.1 via Docker Desktop's internal `192.168.65.254` bridge while keeping host `ollama serve` bound strictly to `127.0.0.1:11434`); TLS/auth depends on the host Ollama setup. Never expose Ollama publicly (`0.0.0.0`) without reverse-proxy authentication and firewall rules.
4. **LLM & Grounding Semantic Accuracy:** While SQLGlot, DuckDB, `MetricResolver`, and strict comparative `verify_narrative_grounding` (with natural-language month alias resolution and deterministic time-series fallback) enforce structural safety and catch invented numbers, swapped extrema, wrong entity-value bindings, unsupported percentages, scale mismatches, and sign omissions, automated checks still do not guarantee 100% semantic accuracy on every domain phrasing; the UI therefore exposes validated SQL, filters, assumptions, and result tables for direct human inspection.
