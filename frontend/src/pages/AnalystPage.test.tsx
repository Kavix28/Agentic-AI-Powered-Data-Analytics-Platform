import { MemoryRouter } from "react-router-dom";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { SessionProvider } from "@/context/SessionContext";
import { AnalystPage } from "@/pages/AnalystPage";

const plotlyReactMock = vi.fn(async () => undefined);
const plotlyPurgeMock = vi.fn();

vi.mock("plotly.js-dist-min", () => ({
  default: {
    react: plotlyReactMock,
    purge: plotlyPurgeMock,
    downloadImage: vi.fn(async () => undefined),
    Plots: { resize: vi.fn() },
  },
}));

const SESSION_ID = "sess_chat0123456789abcdef01234567";

const SAMPLE_CHAT_RESPONSE = {
  message_id: "msg_a1",
  analysis_id: "run_1",
  session_id: SESSION_ID,
  intent: "ranking",
  answer: "The **North** region generated the highest revenue at **$215,956.20**.",
  insights: ["North generated $215,956.20 across 85 orders."],
  table_columns: ["region", "total_revenue", "order_count"],
  table_rows: [
    { region: "North", total_revenue: 215956.2, order_count: 85 },
    { region: "West", total_revenue: 30680.25, order_count: 24 },
  ],
  row_count_total: 4,
  truncated: true,
  sql: "SELECT region, ROUND(SUM(revenue), 2) AS total_revenue, COUNT(*) AS order_count FROM sales GROUP BY region ORDER BY total_revenue DESC LIMIT 1000",
  pandas_code: "result = sales.groupby('region')['revenue'].sum()",
  charts: [
    {
      chart_type: "bar",
      title: "Revenue by Region",
      subtitle: null,
      data: [{ type: "bar", x: ["North", "West"], y: [215956.2, 30680.25] }],
      layout: { xaxis: { title: "region" }, yaxis: { title: "total_revenue" } },
      source_columns: ["region", "total_revenue"],
      point_count: 2,
    },
  ],
  anomalies: [],
  evidence: {
    datasets_used: ["sales"],
    columns_used: ["region", "revenue"],
    filters_applied: [],
    calculations: ["SUM(revenue)"],
    grouping_dimensions: ["region"],
    validated_sql: "SELECT region ...",
    methodology: "Grouped row-level revenue by region via DuckDB SQL.",
    truncated: true,
    row_count_analyzed: 4,
    assumptions: ["Each row represents one order transaction."],
    limitations: ["Truncated display indicator enabled."],
  },
  warnings: ["Numeric grounding check flagged unverified figure(s) (100) not present verbatim."],
  follow_up_suggestions: ["Generate SQL for this analysis."],
  execution_meta: {
    provider: "ollama",
    model: "qwen3.5:4b",
    total_duration_ms: 420,
    sql_execution_ms: 8,
    tool_durations_ms: { execute_sql: 8 },
    stage_durations_ms: { "6_validate_execute_sql": 8 },
    retry_count: 0,
    validation_failures: 0,
    token_usage: { prompt_tokens: 100, completion_tokens: 50, total_tokens: 150 },
    status: "succeeded",
  },
  invalidated: false,
};

function jsonRes(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  plotlyReactMock.mockClear();
  plotlyPurgeMock.mockClear();
  window.sessionStorage.clear();
});

describe("AnalystPage", () => {
  it("renders empty state, blocks duplicate submits during loading, renders chart/SQL/Pandas/evidence, and clicks follow-up", async () => {
    window.sessionStorage.setItem("datalens-session-id", SESSION_ID);
    let chatPostCount = 0;
    const storedMessages: unknown[] = [];

    let resolveChat!: (res: Response) => void;

    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = (init?.method ?? "GET").toUpperCase();

        if (url.endsWith("/api/v1/health")) {
          return Promise.resolve(
            jsonRes({
              status: "ok",
              app_name: "DataLens AI",
              environment: "test",
              version: "0.1.0",
              llm_provider: "ollama",
              llm_model: "qwen3.5:4b",
              llm_configured: true,
              llm_status_reason: null,
              sqlite_ok: true,
              schema_version: 3,
            }),
          );
        }
        if (url.endsWith("/api/v1/ready")) {
          return Promise.resolve(
            jsonRes({ status: "ready", sqlite_ok: true, schema_version: 3, upload_dir_writable: true }),
          );
        }
        if (url.endsWith("/api/v1/providers/status")) {
          return Promise.resolve(
            jsonRes({
              provider: "ollama",
              model: "qwen3.5:4b",
              configured: true,
              available: true,
              reason: null,
              privacy_mode: "local",
            }),
          );
        }
        if (url.endsWith(`/api/v1/sessions/${SESSION_ID}`)) {
          return Promise.resolve(
            jsonRes({
              session_id: SESSION_ID,
              created_at: "2026-12-16T00:00:00Z",
              updated_at: "2026-12-16T00:00:00Z",
              expires_at: "2026-12-17T00:00:00Z",
              last_active_dataset_id: "ds_1",
              dataset_count: 1,
              message_count: storedMessages.length,
            }),
          );
        }
        if (url.endsWith(`/api/v1/sessions/${SESSION_ID}/datasets`)) {
          return Promise.resolve(
            jsonRes({
              datasets: [
                {
                  dataset_id: "ds_1",
                  session_id: SESSION_ID,
                  original_filename: "sales.csv",
                  table_name: "sales",
                  file_size_bytes: 11613,
                  sha256: "h1",
                  row_count: 158,
                  column_count: 11,
                  missing_value_count: 0,
                  duplicate_row_count: 0,
                  quality_score: 100,
                  processing_status: "ready",
                  normalization_notes: [],
                  created_at: "2026-12-16T00:00:00Z",
                  columns: [
                    {
                      column_id: "c1",
                      ordinal_position: 0,
                      original_name: "region",
                      column_name: "region",
                      logical_type: "string",
                      physical_type: "VARCHAR",
                      classification: "categorical",
                      nullable: false,
                      missing_count: 0,
                      missing_pct: 0,
                      unique_count: 4,
                      sample_values: [],
                      ambiguous_date_format: false,
                    },
                    {
                      column_id: "c2",
                      ordinal_position: 1,
                      original_name: "revenue",
                      column_name: "revenue",
                      logical_type: "float",
                      physical_type: "DOUBLE",
                      classification: "numeric",
                      nullable: false,
                      missing_count: 0,
                      missing_pct: 0,
                      unique_count: 120,
                      sample_values: [],
                      ambiguous_date_format: false,
                    },
                  ],
                  preview_rows: [],
                  suggested_questions: ["Which region generated the highest revenue?"],
                },
              ],
            }),
          );
        }
        if (url.includes("/relationships")) return Promise.resolve(jsonRes({ relationships: [] }));
        if (url.includes("/messages")) {
          return Promise.resolve(
            jsonRes({ messages: storedMessages, total: storedMessages.length, limit: 100, offset: 0 }),
          );
        }
        if (url.endsWith(`/api/v1/sessions/${SESSION_ID}/chat`) && method === "POST") {
          chatPostCount += 1;
          const payload = JSON.parse(String(init?.body ?? "{}"));
          storedMessages.push(
            {
              message_id: `u_${chatPostCount}`,
              session_id: SESSION_ID,
              role: "user",
              content: payload.question,
              analysis_id: null,
              response: null,
              created_at: "2026-12-16T00:00:01Z",
            },
            {
              message_id: `a_${chatPostCount}`,
              session_id: SESSION_ID,
              role: "assistant",
              content: SAMPLE_CHAT_RESPONSE.answer,
              analysis_id: SAMPLE_CHAT_RESPONSE.analysis_id,
              response: SAMPLE_CHAT_RESPONSE,
              created_at: "2026-12-16T00:00:02Z",
            },
          );
          if (chatPostCount === 1) {
            return new Promise<Response>((resolve) => {
              resolveChat = resolve;
            });
          }
          return Promise.resolve(jsonRes(SAMPLE_CHAT_RESPONSE));
        }
        return Promise.resolve(jsonRes({}, 404));
      }),
    );

    const user = userEvent.setup();
    render(
      <MemoryRouter>
        <SessionProvider>
          <AnalystPage />
        </SessionProvider>
      </MemoryRouter>,
    );

    await waitFor(() => expect(screen.getByText("Ask anything about your data.")).toBeInTheDocument());

    const input = screen.getByLabelText("Ask a question about your datasets");
    await user.type(input, "Which region generated the highest revenue?");
    const sendBtn = screen.getByRole("button", { name: "Ask Analyst" });
    await user.click(sendBtn);

    // Loading state visible and duplicate submit prevented while in flight
    expect(screen.getByText("Analyzing your data...")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Analyzing/i }));
    expect(chatPostCount).toBe(1);

    resolveChat(jsonRes(SAMPLE_CHAT_RESPONSE));

    await waitFor(() => {
      expect(screen.getByText(/generated the highest revenue at/i)).toBeInTheDocument();
    });

    // Chart rendered via Plotly
    await waitFor(() => expect(plotlyReactMock).toHaveBeenCalled());
    expect(screen.getByText("Result truncated to query row cap")).toBeInTheDocument();

    // Expand SQL and Pandas reference panels
    fireEvent.click(screen.getByRole("button", { name: /^Validated DuckDB SQL/i }));
    expect(screen.getAllByText(/SELECT/i).length).toBeGreaterThan(0);

    fireEvent.click(screen.getByRole("button", { name: /^Equivalent Pandas Reference/i }));
    expect(
      screen.getByText("Reference code for reproducing this analysis. Not executed by DataLens AI."),
    ).toBeInTheDocument();

    // Expand Evidence panel and verify grounding warning notice
    fireEvent.click(screen.getByRole("button", { name: /How this was calculated/i }));
    expect(screen.getByText(/Grouped row-level revenue by region via DuckDB SQL/i)).toBeInTheDocument();
    expect(screen.getByText(/does not guarantee semantic correctness/i)).toBeInTheDocument();

    // Click follow-up triggers second chat POST
    await user.click(screen.getByRole("button", { name: "Generate SQL for this analysis." }));
    await waitFor(() => expect(chatPostCount).toBe(2));
  });

  it("restores persisted/invalidated history without re-running queries and preserves draft on provider error", async () => {
    window.sessionStorage.setItem("datalens-session-id", SESSION_ID);
    let chatPostCalls = 0;

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = (init?.method ?? "GET").toUpperCase();
        if (url.endsWith("/api/v1/health")) {
          return jsonRes({
            status: "ok",
            app_name: "DataLens AI",
            environment: "test",
            version: "0.1.0",
            llm_provider: "gemini",
            llm_model: null,
            llm_configured: false,
            llm_status_reason: "Missing key",
            sqlite_ok: true,
            schema_version: 3,
          });
        }
        if (url.endsWith("/api/v1/ready")) {
          return jsonRes({ status: "ready", sqlite_ok: true, schema_version: 3, upload_dir_writable: true });
        }
        if (url.endsWith("/api/v1/providers/status")) {
          return jsonRes({
            provider: "gemini",
            model: null,
            configured: false,
            available: false,
            reason: "Missing GEMINI_API_KEY",
            privacy_mode: "cloud_metadata_only",
          });
        }
        if (url.endsWith(`/api/v1/sessions/${SESSION_ID}`)) {
          return jsonRes({
            session_id: SESSION_ID,
            created_at: "2026-12-16T00:00:00Z",
            updated_at: "2026-12-16T00:00:00Z",
            expires_at: "2026-12-17T00:00:00Z",
            last_active_dataset_id: "ds_1",
            dataset_count: 1,
            message_count: 2,
          });
        }
        if (url.endsWith(`/api/v1/sessions/${SESSION_ID}/datasets`)) {
          return jsonRes({
            datasets: [
              {
                dataset_id: "ds_1",
                session_id: SESSION_ID,
                original_filename: "sales.csv",
                table_name: "sales",
                file_size_bytes: 100,
                sha256: "h1",
                row_count: 10,
                column_count: 2,
                missing_value_count: 0,
                duplicate_row_count: 0,
                quality_score: 100,
                processing_status: "ready",
                normalization_notes: [],
                created_at: "2026-12-16T00:00:00Z",
                columns: [],
                preview_rows: [],
                suggested_questions: [],
              },
            ],
          });
        }
        if (url.includes("/relationships")) return jsonRes({ relationships: [] });
        if (url.includes("/messages")) {
          return jsonRes({
            messages: [
              {
                message_id: "m1",
                session_id: SESSION_ID,
                role: "user",
                content: "Old query",
                analysis_id: null,
                response: null,
                created_at: "2026-12-16T00:00:00Z",
              },
              {
                message_id: "m2",
                session_id: SESSION_ID,
                role: "assistant",
                content: SAMPLE_CHAT_RESPONSE.answer,
                analysis_id: SAMPLE_CHAT_RESPONSE.analysis_id,
                response: { ...SAMPLE_CHAT_RESPONSE, charts: [], invalidated: true },
                created_at: "2026-12-16T00:00:01Z",
              },
            ],
            total: 2,
            limit: 100,
            offset: 0,
          });
        }
        if (url.endsWith(`/api/v1/sessions/${SESSION_ID}/chat`) && method === "POST") {
          chatPostCalls += 1;
          return jsonRes(
            {
              error: {
                code: "LLM_PROVIDER_NOT_CONFIGURED",
                message: "Selected LLM provider 'gemini' is not configured.",
                details: {},
                request_id: "req_nocreds",
              },
            },
            503,
          );
        }
        return jsonRes({}, 404);
      }),
    );

    const user = userEvent.setup();
    render(
      <MemoryRouter>
        <SessionProvider>
          <AnalystPage />
        </SessionProvider>
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByText(/Stale — source dataset deleted/i)).toBeInTheDocument();
    });
    expect(chatPostCalls).toBe(0);

    const textarea = screen.getByLabelText("Ask a question about your datasets") as HTMLTextAreaElement;
    await user.type(textarea, "Compare profitability");
    await user.click(screen.getByRole("button", { name: "Ask Analyst" }));

    await waitFor(() => {
      expect(screen.getByText(/Selected LLM provider 'gemini' is not configured/i)).toBeInTheDocument();
    });
    // Draft preserved after error
    expect(textarea.value).toBe("Compare profitability");
    expect(screen.getByRole("link", { name: /Settings/i })).toBeInTheDocument();
  });
});
