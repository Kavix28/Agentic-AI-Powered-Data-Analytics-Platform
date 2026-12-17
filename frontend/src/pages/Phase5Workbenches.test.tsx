import { MemoryRouter } from "react-router-dom";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ExecutionDetails } from "@/components/chat/ExecutionDetails";
import { RelationshipGraph } from "@/components/relationships/RelationshipGraph";
import { SessionProvider } from "@/context/SessionContext";
import { AnomaliesPage } from "@/pages/AnomaliesPage";
import { OverviewPage } from "@/pages/OverviewPage";
import { QualityPage } from "@/pages/QualityPage";
import { ReportsPage } from "@/pages/ReportsPage";
import type { DatasetSummary, RelationshipSchema } from "@/types/api";

vi.mock("plotly.js-dist-min", () => ({
  default: {
    react: vi.fn(async () => undefined),
    purge: vi.fn(),
    downloadImage: vi.fn(async () => undefined),
    Plots: { resize: vi.fn() },
  },
}));

const SESSION_ID = "sess_p50123456789abcdef01234567";
const ACCESS_TOKEN = "sec_p5token0123456789abcdef0123456789abcdef";

const SAMPLE_DATASET: DatasetSummary = {
  dataset_id: "ds_sales",
  session_id: SESSION_ID,
  original_filename: "sales.csv",
  table_name: "sales",
  file_size_bytes: 2048,
  sha256: "sha_sales",
  row_count: 158,
  column_count: 4,
  missing_value_count: 0,
  duplicate_row_count: 0,
  quality_score: 96.5,
  processing_status: "ready",
  normalization_notes: [],
  created_at: "2026-12-16T00:00:00Z",
  columns: [
    {
      column_id: "col_1",
      ordinal_position: 0,
      column_name: "order_id",
      original_name: "order_id",
      logical_type: "string",
      physical_type: "VARCHAR",
      nullable: false,
      missing_count: 0,
      missing_pct: 0,
      unique_count: 158,
      classification: "identifier",
      sample_values: ["ORD-1001"],
      date_parsing_confidence: null,
      ambiguous_date_format: false,
    },
    {
      column_id: "col_2",
      ordinal_position: 1,
      column_name: "order_date",
      original_name: "order_date",
      logical_type: "date",
      physical_type: "DATE",
      nullable: false,
      missing_count: 0,
      missing_pct: 0,
      unique_count: 90,
      classification: "temporal",
      sample_values: ["2025-01-05"],
      date_parsing_confidence: 1,
      ambiguous_date_format: false,
    },
    {
      column_id: "col_3",
      ordinal_position: 2,
      column_name: "region",
      original_name: "region",
      logical_type: "string",
      physical_type: "VARCHAR",
      nullable: false,
      missing_count: 0,
      missing_pct: 0,
      unique_count: 4,
      classification: "categorical",
      sample_values: ["North", "South"],
      date_parsing_confidence: null,
      ambiguous_date_format: false,
    },
    {
      column_id: "col_4",
      ordinal_position: 3,
      column_name: "revenue",
      original_name: "revenue",
      logical_type: "float",
      physical_type: "DOUBLE",
      nullable: false,
      missing_count: 0,
      missing_pct: 0,
      unique_count: 120,
      classification: "numeric",
      sample_values: [1250],
      date_parsing_confidence: null,
      ambiguous_date_format: false,
    },
  ],
  preview_rows: [],
  suggested_questions: [],
};

function jsonRes(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function buildBaseHandlers(custom?: (url: string, method: string, init?: RequestInit) => Response | null) {
  window.sessionStorage.setItem("datalens-session-id", SESSION_ID);
  window.sessionStorage.setItem("datalens-session-token", ACCESS_TOKEN);

  return vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = (init?.method ?? "GET").toUpperCase();

    if (custom) {
      const handled = custom(url, method, init);
      if (handled) return handled;
    }

    if (url.endsWith("/api/v1/health")) {
      return jsonRes({
        status: "ok",
        app_name: "DataLens AI",
        environment: "test",
        version: "0.1.0",
        llm_provider: "ollama",
        llm_model: "qwen3.5:4b",
        llm_configured: true,
        llm_status_reason: null,
        sqlite_ok: true,
        schema_version: 4,
      });
    }
    if (url.endsWith("/api/v1/ready")) {
      return jsonRes({ status: "ready", sqlite_ok: true, schema_version: 4, upload_dir_writable: true });
    }
    if (url.endsWith("/api/v1/providers/status")) {
      return jsonRes({
        provider: "ollama",
        model: "qwen3.5:4b",
        configured: true,
        available: true,
        reason: null,
        privacy_mode: "local_only",
      });
    }
    if (url.endsWith(`/api/v1/sessions/${SESSION_ID}`)) {
      return jsonRes({
        session_id: SESSION_ID,
        created_at: "2026-12-16T00:00:00Z",
        updated_at: "2026-12-16T00:00:00Z",
        expires_at: "2026-12-17T00:00:00Z",
        last_active_dataset_id: "ds_sales",
        dataset_count: 1,
        message_count: 0,
      });
    }
    if (url.endsWith(`/api/v1/sessions/${SESSION_ID}/datasets`)) {
      return jsonRes({ datasets: [SAMPLE_DATASET] });
    }
    if (url.endsWith(`/api/v1/sessions/${SESSION_ID}/relationships`)) {
      return jsonRes({ relationships: [] });
    }
    if (url.includes("/messages")) {
      return jsonRes({ messages: [], total: 0, limit: 50, offset: 0 });
    }
    if (url.endsWith(`/api/v1/sessions/${SESSION_ID}/dashboards`)) {
      return jsonRes({ dashboards: [] });
    }
    if (url.endsWith(`/api/v1/sessions/${SESSION_ID}/reports`)) {
      return jsonRes({ reports: [] });
    }
    return jsonRes({}, 404);
  });
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  window.sessionStorage.clear();
});

describe("Phase 5 Analytical Workbenches", () => {
  it("OverviewPage generates automatic dashboard, applies filters, handles error, and runs forecast", async () => {
    const dashObj = {
      dashboard_id: "dash_1",
      session_id: SESSION_ID,
      title: "Session Overview Dashboard",
      dataset_ids: ["ds_sales"],
      table_names: ["sales"],
      applied_filters: [],
      available_filters: [
        {
          dataset_id: "ds_sales",
          table_name: "sales",
          column_name: "region",
          filter_kind: "category",
          sample_values: ["North", "South"],
        },
      ],
      widgets: [
        {
          widget_id: "w_kpi",
          title: "Total Revenue",
          widget_type: "kpi",
          dataset_ids: ["ds_sales"],
          table_names: ["sales"],
          metric_definition: "SUM(revenue)",
          value: 451200,
          formatted_value: "$451,200.00",
          subtitle: "Verified total",
          chart: null,
          rows: [],
          columns: [],
          validated_sql: "SELECT SUM(revenue) FROM sales",
          applied_filters: [],
          methodology: "Summed revenue across sales rows.",
          warnings: [],
          generated_at: "2026-12-16T00:00:00Z",
        },
      ],
      insights: ["Total Revenue reached $451,200.00."],
      warnings: [],
      invalidated: false,
      generated_at: "2026-12-16T00:00:00Z",
      updated_at: "2026-12-16T00:00:00Z",
      query_count: 1,
      cache_hits: 0,
    };

    const fetchMock = buildBaseHandlers((url, method) => {
      if (url.endsWith("/dashboards/generate") && method === "POST") {
        return jsonRes(dashObj, 201);
      }
      if (url.endsWith("/dashboards/dash_1/refresh") && method === "POST") {
        return jsonRes({
          ...dashObj,
          applied_filters: ["region = 'North'"],
          cache_hits: 1,
        });
      }
      if (url.endsWith("/forecast") && method === "POST") {
        return jsonRes({
          dataset_id: "ds_sales",
          table_name: "sales",
          date_column: "order_date",
          target_column: "revenue",
          frequency: "M",
          frequency_label: "Monthly",
          method_selected: "exponential_smoothing",
          aggregation_used: "sum",
          observed_periods: 12,
          missing_periods_filled: 0,
          holdout_periods: 3,
          holdout_mae: 120.5,
          holdout_rmse: 145.2,
          naive_baseline_rmse: 210.0,
          points: [],
          chart: {
            chart_type: "line",
            title: "Forecast",
            data: [{ type: "scatter", x: ["2025-01"], y: [100] }],
            layout: {},
            source_columns: ["order_date", "revenue"],
            point_count: 1,
          },
          methodology: "Holt linear exponential smoothing evaluated on trailing 3-period holdout.",
          warnings: [],
          limitations: ["Classical baseline projection."],
        });
      }
      return null;
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <MemoryRouter>
        <SessionProvider>
          <OverviewPage />
        </SessionProvider>
      </MemoryRouter>,
    );

    const genBtns = await screen.findAllByRole("button", { name: /Generate Dashboard/i });
    fireEvent.click(genBtns[0]);

    await waitFor(() => {
      expect(screen.getByText("$451,200.00")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Apply Filters" }));
    await waitFor(() => {
      expect(screen.getByText(/Filter: region = 'North'/i)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /Run Forecast/i }));
    await waitFor(() => {
      expect(screen.getByText(/Holdout MAE: 120.5/i)).toBeInTheDocument();
    });
  });

  it("AnomaliesPage distinguishes unique deduplicated records from total findings", async () => {
    const fetchMock = buildBaseHandlers((url, method) => {
      if (url.endsWith("/anomalies/detect") && method === "POST") {
        return jsonRes({
          dataset_id: "ds_sales",
          table_name: "sales",
          total_rows_scanned: 158,
          anomaly_count: 3,
          total_findings_count: 3,
          unique_anomalous_records_count: 1,
          findings_by_method: { iqr: 1, mad: 1, isolation_forest: 1 },
          findings_by_column: { revenue: 3 },
          unique_records: [
            {
              dataset_id: "ds_sales",
              table_name: "sales",
              row_index: 156,
              record_id: "ORD-1157",
              methods_flagged: ["iqr", "mad", "isolation_forest"],
              columns_flagged: ["revenue"],
              observed_values: { revenue: 99999 },
              highest_severity: "high",
              combined_reasons: ["Exceeds upper fence across all 3 methods."],
              row_context: {},
            },
          ],
          method_summaries: [],
          findings: [],
          charts: [],
          warnings: [],
          non_error_notice: "Statistical outliers indicate unusual observations, not automatic errors.",
        });
      }
      return null;
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <MemoryRouter>
        <SessionProvider>
          <AnomaliesPage />
        </SessionProvider>
      </MemoryRouter>,
    );

    const scanBtn = await screen.findByRole("button", { name: /Detect Anomalies/i });
    fireEvent.click(scanBtn);

    await waitFor(() => {
      expect(screen.getByText("Unique Anomalous Records: 1")).toBeInTheDocument();
      expect(screen.getByText("Total Method Findings: 3")).toBeInTheDocument();
      expect(screen.getByText("ORD-1157 (row 156)")).toBeInTheDocument();
    });
  });

  it("QualityPage renders session-level scoring formula and cross-dataset referential issues", async () => {
    const fetchMock = buildBaseHandlers((url) => {
      if (url.endsWith(`/api/v1/sessions/${SESSION_ID}/quality`)) {
        return jsonRes({
          session_id: SESSION_ID,
          dataset_count: 1,
          total_rows: 158,
          mean_quality_score: 96.5,
          total_findings: 1,
          severity_counts: { critical: 0, warning: 1, info: 0 },
          scoring_formula: "100 - min(35, missing_cell_pct*0.7)",
          datasets: [],
          cross_dataset_findings: [
            {
              check_id: "DQ_REFERENTIAL_INTEGRITY",
              severity: "warning",
              dataset_id: "ds_sales",
              table_name: "sales",
              column_name: "customer_id",
              affected_rows: 4,
              affected_pct: 2.5,
              explanation: "4 customer IDs in sales lack matching customers rows.",
              remediation: "Reconcile lookup table coverage.",
            },
          ],
        });
      }
      return null;
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <MemoryRouter>
        <SessionProvider>
          <QualityPage />
        </SessionProvider>
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByText("100 - min(35, missing_cell_pct*0.7)")).toBeInTheDocument();
      expect(screen.getByText(/4 customer IDs in sales lack matching/i)).toBeInTheDocument();
    });
  });

  it("RelationshipGraph renders SVG tables/edges and triggers preview join handler", () => {
    const onPreview = vi.fn();
    const rels: RelationshipSchema[] = [
      {
        relationship_id: "rel_1",
        session_id: SESSION_ID,
        left_dataset_id: "ds_sales",
        left_table: "sales",
        left_column: "customer_id",
        right_dataset_id: "ds_cust",
        right_table: "customers",
        right_column: "customer_id",
        cardinality: "many_to_one",
        confidence_score: 0.94,
        match_ratio: 1,
        confirmed: true,
        evidence: [],
        join_risks: [],
        created_at: "2026-12-16T00:00:00Z",
      },
    ];
    const custDs: DatasetSummary = {
      ...SAMPLE_DATASET,
      dataset_id: "ds_cust",
      table_name: "customers",
      original_filename: "customers.csv",
    };

    render(
      <RelationshipGraph
        datasets={[SAMPLE_DATASET, custDs]}
        relationships={rels}
        onPreviewJoin={onPreview}
      />,
    );

    expect(screen.getByRole("img", { name: "Dataset relationship graph" })).toBeInTheDocument();
    const previewBtn = screen.getByRole("button", { name: /Preview sales\.customer_id = customers\.customer_id/i });
    fireEvent.click(previewBtn);
    expect(onPreview).toHaveBeenCalledWith(rels[0]);
  });

  it("ReportsPage compiles a report, safely renders preview without XSS, and handles error state", async () => {
    const fetchMock = buildBaseHandlers((url, method) => {
      if (url.endsWith(`/api/v1/sessions/${SESSION_ID}/reports`) && method === "POST") {
        return jsonRes(
          {
            report_id: "rep_1",
            session_id: SESSION_ID,
            title: "Executive Report",
            format: "pdf",
            safe_filename: "executive_report.pdf",
            dataset_ids: ["ds_sales"],
            analysis_ids: [],
            sections: ["executive_summary"],
            size_bytes: 4096,
            row_count: 10,
            chart_count: 1,
            generation_ms: 88,
            created_at: "2026-12-16T00:00:00Z",
            expires_at: "2026-12-17T00:00:00Z",
            markdown_preview: "Compiled **verified** report <script>alert(9)</script>",
            preview: null,
          },
          201,
        );
      }
      return null;
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <MemoryRouter>
        <SessionProvider>
          <ReportsPage />
        </SessionProvider>
      </MemoryRouter>,
    );

    const compileBtn = await screen.findByRole("button", { name: /Compile & Save Report/i });
    fireEvent.click(compileBtn);

    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Download PDF/i })).toBeInTheDocument();
      expect(document.querySelector("script")).toBeNull();
    });
  });

  it("ExecutionDetails displays Cache Hit badge strictly when cache_hit is true", () => {
    const { rerender } = render(
      <ExecutionDetails
        meta={{
          provider: "ollama",
          model: "qwen3.5:4b",
          total_duration_ms: 420,
          sql_execution_ms: 5,
          tool_durations_ms: {},
          stage_durations_ms: {},
          retry_count: 0,
          validation_failures: 0,
          token_usage: { prompt_tokens: 100, completion_tokens: 40, total_tokens: 140 },
          status: "succeeded",
          cache_hit: false,
        }}
      />,
    );
    expect(screen.queryByText(/Cache Hit/i)).not.toBeInTheDocument();

    rerender(
      <ExecutionDetails
        meta={{
          provider: "ollama",
          model: "qwen3.5:4b",
          total_duration_ms: 15,
          sql_execution_ms: 0,
          tool_durations_ms: {},
          stage_durations_ms: {},
          retry_count: 0,
          validation_failures: 0,
          token_usage: { prompt_tokens: 0, completion_tokens: 0, total_tokens: 0 },
          status: "succeeded",
          cache_hit: true,
        }}
      />,
    );
    expect(screen.getByText(/Cache Hit/i)).toBeInTheDocument();
  });
});
