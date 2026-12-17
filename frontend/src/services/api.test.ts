import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiClientError, apiClient } from "./api";

afterEach(() => {
  vi.restoreAllMocks();
});

describe("apiClient Phase 2 endpoints", () => {
  it("uploads datasets as multipart FormData with X-Session-ID header", async () => {
    const fetchMock = vi.fn(async () =>
      new Response(
        JSON.stringify({
          upload_mode: "partial_success",
          uploaded: [],
          failed: [],
          detected_relationships: [],
        }),
        { status: 201, headers: { "Content-Type": "application/json" } },
      ),
    );
    vi.stubGlobal("fetch", fetchMock);

    const file = new File(["id,val\n1,10\n"], "sample.csv", { type: "text/csv" });
    await apiClient.uploadDatasets("sess_abc", [file]);

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/v1/sessions/sess_abc/datasets");
    expect(init.method).toBe("POST");
    expect(init.body).toBeInstanceOf(FormData);
    expect(init.headers).toEqual({ "X-Session-ID": "sess_abc" });
  });

  it("executes analytical SQL and normalizes API errors", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            execution_id: "exec_1",
            validated_sql: "SELECT 1",
            columns: ["region"],
            column_types: ["VARCHAR"],
            rows: [{ region: "North" }],
            returned_row_count: 1,
            truncated: false,
            execution_ms: 4,
            referenced_datasets: ["sales"],
            warnings: [],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            error: {
              code: "SQL_VALIDATION_FAILED",
              message: "DROP blocked",
              details: {},
              request_id: "req_sql",
            },
          }),
          { status: 400, headers: { "Content-Type": "application/json" } },
        ),
      );
    vi.stubGlobal("fetch", fetchMock);

    const ok = await apiClient.executeSql("sess_abc", "SELECT region FROM sales");
    expect(ok.rows[0].region).toBe("North");

    await expect(apiClient.executeSql("sess_abc", "DROP TABLE sales")).rejects.toMatchObject({
      name: "Error",
      status: 400,
      code: "SQL_VALIDATION_FAILED",
      requestId: "req_sql",
    } satisfies Partial<ApiClientError>);
  });
});

describe("apiClient Phase 3 endpoints", () => {
  it("submits chat questions, retrieves history/evidence, detects anomalies, and queries provider status", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            provider: "gemini",
            model: "gemini-2.5-flash",
            configured: true,
            available: true,
            reason: null,
            privacy_mode: "cloud_metadata_only",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            message_id: "msg_1",
            analysis_id: "anl_1",
            session_id: "sess_abc",
            intent: "ranking",
            answer: "North generated $215,956.20.",
            insights: [],
            table_columns: ["region", "total_revenue"],
            table_rows: [{ region: "North", total_revenue: 215956.2 }],
            row_count_total: 1,
            truncated: false,
            sql: "SELECT region, SUM(revenue) AS total_revenue FROM sales GROUP BY region",
            pandas_code: null,
            charts: [],
            anomalies: [],
            evidence: {
              datasets_used: ["sales"],
              columns_used: ["region", "revenue"],
              filters_applied: [],
              calculations: ["SUM(revenue)"],
              grouping_dimensions: ["region"],
              validated_sql: "SELECT region, SUM(revenue) AS total_revenue FROM sales GROUP BY region",
              methodology: "Aggregated revenue by region.",
              truncated: false,
              row_count_analyzed: 1,
              assumptions: [],
              limitations: [],
            },
            warnings: [],
            follow_up_suggestions: [],
            execution_meta: {
              provider: "gemini",
              model: "gemini-2.5-flash",
              total_duration_ms: 42,
              sql_execution_ms: 5,
              tool_durations_ms: {},
              stage_durations_ms: {},
              retry_count: 0,
              validation_failures: 0,
              token_usage: { prompt_tokens: 10, completion_tokens: 20, total_tokens: 30 },
              status: "succeeded",
            },
            invalidated: false,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ messages: [], total: 0, limit: 20, offset: 5 }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            dataset_id: "ds_1",
            table_name: "sales",
            total_rows_scanned: 158,
            anomaly_count: 1,
            method_summaries: [],
            findings: [],
            charts: [],
            warnings: [],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      );
    vi.stubGlobal("fetch", fetchMock);

    const status = await apiClient.getProviderStatus();
    expect(status.privacy_mode).toBe("cloud_metadata_only");

    const chatRes = await apiClient.chat("sess_abc", {
      question: "Which region generated the highest revenue?",
      chart_preference: "bar",
    });
    expect(chatRes.analysis_id).toBe("anl_1");
    expect(chatRes.evidence.datasets_used).toEqual(["sales"]);

    const history = await apiClient.listMessages("sess_abc", 20, 5);
    expect(history.offset).toBe(5);

    const anomalies = await apiClient.detectAnomalies("sess_abc", { dataset_id: "ds_1", method: "iqr" });
    expect(anomalies.anomaly_count).toBe(1);

    const [, chatInit] = fetchMock.mock.calls[1] as unknown as [string, RequestInit];
    expect(chatInit.method).toBe("POST");
    expect(chatInit.headers).toEqual({
      "Content-Type": "application/json",
      "X-Session-ID": "sess_abc",
    });
  });
});

describe("apiClient Phase 5 endpoints and token propagation", () => {
  it("forwards X-Session-Token from sessionStorage and calls Phase 5 endpoints", async () => {
    window.sessionStorage.setItem("datalens-session-token", "sec_testtoken1234567890abcdef");
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            dashboard_id: "dash_1",
            session_id: "sess_abc",
            title: "Auto Dashboard",
            dataset_ids: ["ds_1"],
            table_names: ["sales"],
            applied_filters: [],
            available_filters: [],
            widgets: [],
            insights: [],
            warnings: [],
            invalidated: false,
            generated_at: "2026-12-16T00:00:00Z",
            updated_at: "2026-12-16T00:00:00Z",
            query_count: 1,
            cache_hits: 0,
          }),
          { status: 201, headers: { "Content-Type": "application/json" } },
        ),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ session_entries: 2, session_bytes: 512, hits: 1, misses: 1 }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      )
      .mockResolvedValueOnce(
        new Response(new Blob(["%PDF-1.4"], { type: "application/pdf" }), { status: 200 }),
      );
    vi.stubGlobal("fetch", fetchMock);

    try {
      const dash = await apiClient.generateDashboard("sess_abc", { dataset_ids: ["ds_1"] });
      expect(dash.dashboard_id).toBe("dash_1");

      const stats = await apiClient.getCacheStats("sess_abc");
      expect(stats.hits).toBe(1);

      const blob = await apiClient.downloadReportBlob("sess_abc", "rep_1");
      expect(blob.size).toBeGreaterThan(0);

      const [, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
      expect(init.headers).toEqual({
        "Content-Type": "application/json",
        "X-Session-ID": "sess_abc",
        "X-Session-Token": "sec_testtoken1234567890abcdef",
      });
    } finally {
      window.sessionStorage.removeItem("datalens-session-token");
    }
  });
});
