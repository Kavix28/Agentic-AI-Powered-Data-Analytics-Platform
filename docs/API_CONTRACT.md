# DataLens AI — API Contract (`/api/v1`)

## 1. Conventions

- **Base URL:** `/api/v1` (served behind Vite proxy in local dev or Nginx in Docker Compose).
- **Content-Type:** `application/json` for standard endpoints; `multipart/form-data` for CSV uploads.
- **Request Tracing:** Server accepts optional `X-Request-ID` header and always echoes `X-Request-ID` in response headers and structured logs.
- **Session Isolation:** All dataset, quality, relationship, dashboard, chat, anomaly, forecast, and report operations are scoped strictly to `{session_id}` in the REST URL path alongside `X-Session-ID` and SHA-256 verified `X-Session-Token` (`Authorization: Bearer`) secret headers (`REQUIRE_SESSION_TOKEN=true` default; enforced strictly when `APP_ENV=production`).

### Standard Error Response Envelope
All `4xx` / `5xx` errors return a uniform JSON schema without stack traces or secrets:

```json
{
  "error": {
    "code": "SQL_VALIDATION_FAILED",
    "message": "Query blocked because it references an unknown or unauthorized table.",
    "details": {
      "disallowed_tables": ["other_session_table"]
    },
    "request_id": "req_9f2a1d8c"
  }
}
```

Standard error codes: `INVALID_CSV`, `FILE_TOO_LARGE`, `DATASET_TOO_LARGE`, `DUPLICATE_DATASET`, `SESSION_FILE_LIMIT_REACHED`, `SESSION_NOT_FOUND`, `SESSION_EXPIRED`, `INVALID_SESSION_ID`, `INVALID_SESSION_CREDENTIAL`, `SESSION_ACCESS_DENIED`, `DATASET_NOT_FOUND`, `RELATIONSHIP_NOT_FOUND`, `INVALID_RELATIONSHIP`, `INCOMPATIBLE_JOIN_COLUMNS`, `DASHBOARD_NOT_FOUND`, `REPORT_NOT_FOUND`, `REPORT_TOO_LARGE`, `EMPTY_REPORT_SCOPE`, `FORECAST_INVALID_COLUMNS`, `INSUFFICIENT_TIME_SERIES_DATA`, `NO_DATASETS_IN_SESSION`, `ANALYSIS_NOT_FOUND`, `SQL_VALIDATION_FAILED`, `SQL_EXECUTION_ERROR`, `QUERY_TIMEOUT`, `TOOL_NOT_ALLOWED`, `LLM_PROVIDER_NOT_CONFIGURED`, `LLM_INVALID_CREDENTIALS`, `LLM_UNSUPPORTED_MODEL`, `LLM_RATE_LIMITED`, `LLM_TIMEOUT`, `LLM_CONTEXT_EXCEEDED`, `LLM_INVALID_OUTPUT`, `LLM_PROVIDER_UNAVAILABLE`, `INTERNAL_ERROR`.

---

## 2. Endpoints

### 2.1 Health & Configuration Status
- **`GET /api/v1/health`**
  - **Purpose:** Liveness and non-sensitive runtime status check.
  - **Response `200 OK`:**
    ```json
    {
      "status": "ok",
      "app_name": "DataLens AI",
      "environment": "development",
      "version": "0.1.0",
      "llm_provider": "gemini",
      "llm_model": null,
      "llm_configured": false,
      "llm_status_reason": "Missing required environment configuration: GEMINI_API_KEY, GEMINI_MODEL",
      "sqlite_ok": true,
      "schema_version": 4,
      "max_upload_size_mb": 25,
      "max_files_per_session": 10
    }
    ```
- **`GET /api/v1/ready`**
  - **Purpose:** Readiness probe verifying SQLite responsiveness, schema version (`4`), and writable upload storage (`503` if degraded).
- **`GET /api/v1/providers/status`**
  - **Purpose:** Non-sensitive active LLM provider configuration, live reachability check, and privacy mode (`"local"`, `"cloud_metadata_only"`, or `"cloud_with_samples"`). Never exposes API keys or secrets.

---

### 2.2 Sessions
- **`POST /api/v1/sessions`**
  - **Purpose:** Create an isolated workspace session and issue an independent CSPRNG `access_token` (`sec_<48-hex>`, stored as a SHA-256 `token_hash` on the server).
  - **Response `201 Created`:**
    ```json
    {
      "session_id": "sess_a7f9c12d84e34c18",
      "access_token": "sec_...",
      "created_at": "2026-12-16T10:00:00Z",
      "expires_at": "2026-12-17T10:00:00Z",
      "dataset_count": 0,
      "message_count": 0
    }
    ```
- **`GET /api/v1/sessions/{session_id}`**
  - **Purpose:** Retrieve session metadata, uploaded datasets, and conversation message count.
  - **Errors:** `404 SESSION_NOT_FOUND`
- **`DELETE /api/v1/sessions/{session_id}`**
  - **Purpose:** Delete session metadata, cached results, chat history, and uploaded files.
  - **Response `204 No Content`**

---

### 2.3 Datasets & Multi-File Relationships
- **`POST /api/v1/sessions/{session_id}/datasets`**
  - **Purpose:** Upload and validate one or more CSV files (`files`: `list[UploadFile]`). Uses **partial-success** semantics: each file is validated atomically; if at least one succeeds, returns `201 Created` with `uploaded[]`, `failed[]`, and updated `detected_relationships[]`; if all files fail, returns the primary error (`400`/`409`/`413`).
  - **Validation Limits:** `.csv` extension, streamed max file size (`25 MB` default), max files per session (`10`), max rows (`250,000`), max columns (`200`), valid header row, UTF-8 / UTF-8-BOM / printable Latin-1 decoding, duplicate SHA-256 rejection within session.
  - **Errors:** `400 INVALID_CSV`, `400 SESSION_FILE_LIMIT_REACHED`, `409 DUPLICATE_DATASET`, `413 FILE_TOO_LARGE`, `404 SESSION_NOT_FOUND`

- **`GET /api/v1/sessions/{session_id}/datasets`**
  - **Purpose:** List all datasets registered in the active session.
- **`GET /api/v1/sessions/{session_id}/datasets/{dataset_id}`**
  - **Purpose:** Return dataset summary, inferred column schemas, normalization notes, suggested questions, and first 25 preview rows.
- **`GET /api/v1/sessions/{session_id}/datasets/{dataset_id}/preview`**
  - **Query Params:** `limit` (`1..200`, default `50`), `offset` (`>= 0`, default `0`).
  - **Purpose:** Paginated raw-display row preview preserving original column display names.
- **`GET /api/v1/sessions/{session_id}/datasets/{dataset_id}/schema`**
  - **Purpose:** Full inferred column metadata and deterministic `original_name -> sanitized_name` identifier mapping.
- **`GET /api/v1/sessions/{session_id}/datasets/{dataset_id}/profile`**
  - **Purpose:** Bounded descriptive statistics profile (numeric quartiles/mean/std/sum, categorical top-10 frequencies & cardinality, temporal range).
- **`GET /api/v1/sessions/{session_id}/datasets/{dataset_id}/quality`**
  - **Purpose:** Deterministic data quality findings (`info`/`warning`/`critical`) and transparent quality score breakdown.
- **`DELETE /api/v1/sessions/{session_id}/datasets/{dataset_id}`**
  - **Purpose:** Remove dataset record, confined CSV file, dependent relationships, and invalidated query cache (`204 No Content`).
- **`GET /api/v1/sessions/{session_id}/relationships`**
  - **Purpose:** List candidate and confirmed multi-file join relationships (`cardinality`, `match_ratio`, `confidence_score`, `evidence`, `join_risks`, `confirmed`).
- **`POST /api/v1/sessions/{session_id}/relationships/detect`**
  - **Purpose:** Scan all datasets in the active session for candidate join keys, preserving existing user-confirmed relationships.
- **`POST /api/v1/sessions/{session_id}/relationships`**
  - **Purpose:** Explicitly create or confirm a validated join relationship (`left_dataset_id`, `left_column`, `right_dataset_id`, `right_column`, `confirmed`). Rejects incompatible column types or zero overlap (`400 INCOMPATIBLE_JOIN_COLUMNS`).
- **`DELETE /api/v1/sessions/{session_id}/relationships/{relationship_id}`**
  - **Purpose:** Delete a relationship (`204 No Content`).

### 2.3.1 SQL Validation & Sandboxed Execution
- **`POST /api/v1/sessions/{session_id}/analysis/sql/validate`**
  - **Request Body:** `{"sql": "SELECT ..."}`
  - **Purpose:** Validate SQL against active session tables using SQLGlot AST allowlist (`valid`, `normalized_sql`, `referenced_tables`, `applied_limit`, `warnings`, `error`).
- **`POST /api/v1/sessions/{session_id}/analysis/sql/execute`**
  - **Request Body:** `{"sql": "SELECT ..."}`
  - **Purpose:** Validate and execute read-only SQL inside an isolated ephemeral `:memory:` DuckDB instance (`execution_id`, `validated_sql`, `columns`, `column_types`, `rows`, `returned_row_count`, `truncated`, `execution_ms`, `referenced_datasets`, `warnings`).

---

### 2.4 Conversational AI Analyst & Memory
- **`POST /api/v1/sessions/{session_id}/chat`**
  - **Purpose:** Execute the bounded 10-stage LangGraph workflow for a natural language analytical question.
  - **Request Body:**
    ```json
    {
      "question": "Which region generated the highest revenue?",
      "dataset_ids": ["ds_01"],
      "chart_preference": "auto",
      "previous_analysis_id": null
    }
    ```
    *(If `dataset_ids` is omitted, the agent selects relevant tables from all session datasets.)*
  - **Response `200 OK`:**
    ```json
    {
      "message_id": "msg_a1b2c3d4e5f6",
      "analysis_id": "run_9876543210ab",
      "session_id": "sess_a7f9c12d84e34c180123456789abcdef",
      "intent": "ranking",
      "answer": "Top result: region=North, total_revenue=215956.2, order_count=85 (across 4 returned row(s)).",
      "insights": [
        "region=North, total_revenue=215956.2, order_count=85"
      ],
      "sql": "SELECT region, ROUND(SUM(revenue), 2) AS total_revenue, COUNT(*) AS order_count FROM sales GROUP BY region ORDER BY total_revenue DESC LIMIT 1000",
      "pandas_code": "df = sales.copy() ...",
      "table_columns": ["region", "total_revenue", "order_count"],
      "table_rows": [
        {"region": "North", "total_revenue": 215956.2, "order_count": 85}
      ],
      "row_count_total": 4,
      "truncated": false,
      "charts": [
        {
          "chart_type": "bar",
          "title": "Rank regions by total revenue descending",
          "subtitle": null,
          "data": [{"type": "bar", "x": ["North", "West", "South", "East"], "y": [215956.2, 30680.25, 24106.65, 18849.2]}],
          "layout": {"xaxis": {"title": "region"}, "yaxis": {"title": "total_revenue"}},
          "source_columns": ["region", "total_revenue"],
          "point_count": 4
        }
      ],
      "anomalies": [],
      "evidence": {
        "datasets_used": ["sales"],
        "columns_used": ["region", "revenue"],
        "filters_applied": [],
        "calculations": ["SUM(revenue)", "COUNT(*)"],
        "grouping_dimensions": ["region"],
        "validated_sql": "SELECT region, ROUND(SUM(revenue), 2) AS total_revenue, COUNT(*) AS order_count FROM sales GROUP BY region ORDER BY total_revenue DESC LIMIT 1000",
        "methodology": "Executed SQLGlot-validated read-only DuckDB SQL against session-isolated datasets.",
        "truncated": false,
        "row_count_analyzed": 4,
        "assumptions": [],
        "limitations": []
      },
      "warnings": [],
      "follow_up_suggestions": ["Generate SQL for this analysis", "Show monthly sales trends"],
      "execution_meta": {
        "provider": "gemini",
        "model": "gemini-2.5-flash",
        "total_duration_ms": 210,
        "sql_execution_ms": 6,
        "tool_durations_ms": {},
        "stage_durations_ms": {},
        "retry_count": 0,
        "validation_failures": 0,
        "token_usage": {"prompt_tokens": 120, "completion_tokens": 80, "total_tokens": 200},
        "status": "succeeded"
      },
      "invalidated": false
    }
    ```
  - **Errors:** `401 LLM_INVALID_CREDENTIALS`, `404 DATASET_NOT_FOUND`, `422 VALIDATION_ERROR`, `429 LLM_RATE_LIMITED`, `502 LLM_INVALID_OUTPUT`, `503 LLM_PROVIDER_NOT_CONFIGURED`, `504 LLM_TIMEOUT`, `504 QUERY_TIMEOUT`

- **`GET /api/v1/sessions/{session_id}/messages`**
  - **Query Params:** `limit` (`1..200`, default `50`), `offset` (`>= 0`, default `0`).
  - **Purpose:** Retrieve paginated chronological conversation history and persisted analysis artifacts (`invalidated: true` if dependent dataset was deleted).

- **`GET /api/v1/sessions/{session_id}/analysis/{analysis_id}`**
  - **Purpose:** Retrieve full structured result, evidence, and observability metadata for a specific session analysis run (`404 ANALYSIS_NOT_FOUND` on cross-session or missing ID).

---

### 2.5 Automatic Dashboard, Quality, Join Previews & Query Cache
- **`POST /api/v1/sessions/{session_id}/dashboards/generate`** / **`GET /dashboards`** / **`GET /dashboards/{dashboard_id}`** / **`POST /dashboards/{dashboard_id}/refresh`** / **`GET /dashboards/{dashboard_id}/widgets/{widget_id}`** / **`DELETE /dashboards/{dashboard_id}`** — Generate, retrieve, filter/refresh (server-validated `date_from`/`date_to` and `dimension_value`), inspect widget SQL/methodology, and remove schema-aware automatic dashboards (`404 DASHBOARD_NOT_FOUND`).
- **`GET /api/v1/sessions/{session_id}/quality`** — Aggregated session quality summary, scoring formula, and cross-dataset referential diagnostics (`DQ_REFERENTIAL_INTEGRITY`, `DQ_RELATIONSHIP_RISK`).
- **`POST /api/v1/sessions/{session_id}/relationships/{relationship_id}/preview`** — Bounded read-only join preview returning matched/unmatched key counts, duplicate key counts, row multiplication ratio, aggregation inflation warning, and validated SQL (`columns`/`rows`).
- **`GET /api/v1/sessions/{session_id}/analysis/cache/stats`** & **`DELETE /api/v1/sessions/{session_id}/analysis/cache`** — Inspect session SQLite cache entry count, byte usage, and hit/miss counters or explicitly clear cached entries.

---

### 2.6 Anomaly Detection
- **`POST /api/v1/sessions/{session_id}/anomalies/detect`**
  - **Purpose:** Run deterministic anomaly detection (`iqr`, `mad`, `isolation_forest`, or `auto`) on a dataset or specified numeric columns (excluding identifier columns unless explicitly named).
  - **Request Body:**
    ```json
    {
      "dataset_id": "ds_01",
      "columns": ["revenue", "quantity"],
      "method": "auto",
      "iqr_multiplier": 1.5,
      "mad_threshold": 3.5,
      "contamination": 0.05
    }
    ```
  - **Response `200 OK`:** Returns `dataset_id`, `table_name`, `total_rows_scanned`, `anomaly_count`, `total_findings_count`, `unique_anomalous_records_count`, `findings_by_method`, `findings_by_column`, `unique_records[]` (deduplicated strictly by `(dataset_id, row_index)`), `method_summaries[]`, `findings[]`, `charts[]`, and `warnings[]`.

---

### 2.7 Report Export & Time-Series Forecasting
- **`POST /api/v1/sessions/{session_id}/reports`** / **`GET /reports`** / **`GET /reports/{report_id}`** / **`DELETE /reports/{report_id}`** — Deterministically compile a `pdf`, `csv`, `markdown`, or `html` report artifact from selected datasets, analyses, dashboards, quality findings, and anomalies (`201 Created`; returns `413 REPORT_TOO_LARGE` when exceeding `max_report_bytes`).
- **`GET /api/v1/sessions/{session_id}/reports/{report_id}/download`** — Stream compiled artifact from `upload_dir/<session_id>/reports/` with `Content-Disposition: attachment` and `X-Content-Type-Options: nosniff`.
- **`POST /api/v1/sessions/{session_id}/forecast`** — Classical statistical time-series forecasting (`auto`, `naive`, `exponential_smoothing`) with calendar frequency detection (`D`/`W`/`M`), holdout `MAE`/`RMSE` vs naive baseline, and 95% residual bounds (`400 INSUFFICIENT_TIME_SERIES_DATA` / `400 FORECAST_INVALID_COLUMNS` when ineligible).
