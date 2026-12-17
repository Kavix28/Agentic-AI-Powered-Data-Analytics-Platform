import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "./App";

const HEALTH_PAYLOAD = {
  status: "ok",
  app_name: "DataLens AI",
  environment: "test",
  version: "0.1.0",
  llm_provider: "gemini",
  llm_model: null,
  llm_configured: false,
  llm_status_reason: "Missing GEMINI_API_KEY",
  sqlite_ok: true,
  schema_version: 3,
  max_upload_size_mb: 25,
  max_files_per_session: 10,
};

const READY_PAYLOAD = {
  status: "ready",
  sqlite_ok: true,
  schema_version: 3,
  upload_dir_writable: true,
};

const SESSION_ID = "sess_0123456789abcdef0123456789abcdef";
const SESSION_ID_2 = "sess_fedcba9876543210fedcba9876543210";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  window.sessionStorage.clear();
  window.localStorage.clear();
  document.documentElement.classList.remove("dark");
  window.history.replaceState(null, "", "/");
});

function createShellFetchMock(options?: {
  datasetsCount?: number;
  messageCount?: number;
  restoredSession?: boolean;
}) {
  let currentSessionId = SESSION_ID;
  let createCalls = options?.restoredSession ? 1 : 0;

  return vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = (init?.method ?? "GET").toUpperCase();

    if (url.endsWith("/api/v1/health")) return jsonResponse(HEALTH_PAYLOAD);
    if (url.endsWith("/api/v1/ready")) return jsonResponse(READY_PAYLOAD);
    if (url.endsWith("/api/v1/providers/status")) {
      return jsonResponse({
        provider: "gemini",
        model: null,
        configured: false,
        available: false,
        reason: "Missing GEMINI_API_KEY",
        privacy_mode: "cloud_metadata_only",
      });
    }
    if (url.endsWith("/api/v1/sessions") && method === "POST") {
      createCalls += 1;
      currentSessionId = createCalls === 1 ? SESSION_ID : SESSION_ID_2;
      return jsonResponse(
        {
          session_id: currentSessionId,
          created_at: "2026-12-16T00:00:00Z",
          expires_at: "2026-12-17T00:00:00Z",
          dataset_count: 0,
          message_count: 0,
        },
        201,
      );
    }
    if (url.includes(`/api/v1/sessions/${SESSION_ID}`) && method === "DELETE") {
      return new Response(null, { status: 204 });
    }
    if (url.endsWith(`/api/v1/sessions/${SESSION_ID}`)) {
      return jsonResponse({
        session_id: SESSION_ID,
        created_at: "2026-12-16T00:00:00Z",
        updated_at: "2026-12-16T00:00:00Z",
        expires_at: "2026-12-17T00:00:00Z",
        last_active_dataset_id: null,
        dataset_count: options?.datasetsCount ?? 0,
        message_count: options?.messageCount ?? 0,
      });
    }
    if (url.includes("/datasets")) {
      const ds =
        currentSessionId === SESSION_ID && (options?.datasetsCount ?? 0) > 0
          ? [
              {
                dataset_id: "ds_first123456",
                session_id: SESSION_ID,
                original_filename: "sales.csv",
                table_name: "sales",
                file_size_bytes: 1024,
                sha256: "abc",
                row_count: 158,
                column_count: 11,
                missing_value_count: 0,
                duplicate_row_count: 0,
                quality_score: 98.5,
                processing_status: "ready",
                normalization_notes: [],
                created_at: "2026-12-16T00:00:00Z",
                columns: [],
                preview_rows: [],
                suggested_questions: [],
              },
            ]
          : [];
      return jsonResponse({ datasets: ds });
    }
    if (url.includes("/relationships")) return jsonResponse({ relationships: [] });
    if (url.includes("/messages")) {
      return jsonResponse({ messages: [], total: 0, limit: 100, offset: 0 });
    }
    return jsonResponse({}, 404);
  });
}

describe("App Phase 4 workspace shell", () => {
  it("renders loading state, creates session, masks credential in DOM, and shows Schema v3", async () => {
    vi.stubGlobal("fetch", createShellFetchMock());

    render(<App />);

    expect(screen.getByRole("status", { name: "Loading workspace" })).toBeInTheDocument();

    await waitFor(
      () => {
        expect(screen.getByText("Backend Connected")).toBeInTheDocument();
      },
      { timeout: 5000 },
    );

    expect(screen.getByRole("heading", { name: "DataLens AI" })).toBeInTheDocument();
    const badge = screen.getByTestId("session-id-badge");
    expect(badge).toHaveTextContent("sess_012...cdef");
    // Full bearer credential must never appear verbatim in the DOM
    expect(document.body.textContent).not.toContain(SESSION_ID);
    expect(window.sessionStorage.getItem("datalens-session-id")).toBe(SESSION_ID);
    expect(screen.getByText(/Schema v3/i)).toBeInTheDocument();
  });

  it("restores existing session from sessionStorage with X-Session-ID header", async () => {
    window.sessionStorage.setItem("datalens-session-id", SESSION_ID);
    const fetchMock = createShellFetchMock({ datasetsCount: 1, messageCount: 2 });
    vi.stubGlobal("fetch", fetchMock);

    render(<App />);

    await waitFor(
      () => {
        expect(screen.getByText(/1 datasets/i)).toBeInTheDocument();
      },
      { timeout: 5000 },
    );

    expect(fetchMock).toHaveBeenCalledWith(
      `/api/v1/sessions/${SESSION_ID}`,
      expect.objectContaining({ headers: expect.objectContaining({ "X-Session-ID": SESSION_ID }) }),
    );
  });

  it("navigates across routes, toggles sidebar collapse, and persists dark/light theme", async () => {
    vi.stubGlobal("fetch", createShellFetchMock());
    render(<App />);

    await waitFor(() => expect(screen.getByText("Backend Connected")).toBeInTheDocument(), {
      timeout: 10000,
    });

    fireEvent.click(screen.getByRole("link", { name: /Datasets/i }));
    await waitFor(
      () => {
        expect(screen.getByRole("heading", { name: "Datasets" })).toBeInTheDocument();
      },
      { timeout: 12000 },
    );

    fireEvent.click(screen.getByRole("link", { name: /Anomalies/i }));
    await waitFor(
      () => {
        expect(screen.getByRole("heading", { name: "Anomalies" })).toBeInTheDocument();
      },
      { timeout: 10000 },
    );

    fireEvent.click(screen.getByRole("link", { name: /Settings/i }));
    await waitFor(
      () => {
        expect(screen.getByRole("heading", { name: "Settings" })).toBeInTheDocument();
      },
      { timeout: 10000 },
    );
    expect(screen.getByText(/Cloud Processing \(Google Gemini\)/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Collapse sidebar" }));
    expect(screen.getByRole("button", { name: "Expand sidebar" })).toBeInTheDocument();

    const themeToggle = screen.getByRole("button", { name: "Toggle theme" });
    expect(document.documentElement.classList.contains("dark")).toBe(false);
    fireEvent.click(themeToggle);
    expect(document.documentElement.classList.contains("dark")).toBe(true);
    expect(window.localStorage.getItem("datalens-theme")).toBe("dark");
  }, 30000);

  it("asks confirmation before deleting active session with data and clears cached datasets", async () => {
    window.sessionStorage.setItem("datalens-session-id", SESSION_ID);
    vi.stubGlobal(
      "fetch",
      createShellFetchMock({ datasetsCount: 1, messageCount: 0, restoredSession: true }),
    );

    render(<App />);
    await waitFor(() => expect(screen.getAllByText("sales").length).toBeGreaterThan(0), {
      timeout: 5000,
    });

    fireEvent.click(screen.getByRole("button", { name: "New Session" }));
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(screen.getByText("Start a new session?")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Delete & Start Fresh" }));
    await waitFor(
      () => {
        expect(window.sessionStorage.getItem("datalens-session-id")).toBe(SESSION_ID_2);
      },
      { timeout: 5000 },
    );
    await waitFor(
      () => {
        expect(screen.queryAllByText("sales")).toHaveLength(0);
      },
      { timeout: 5000 },
    );
  });

  it("displays clear error state when backend fails and retries cleanly", async () => {
    let failMode = true;
    const baseMock = createShellFetchMock();
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        if (failMode) {
          return jsonResponse(
            {
              error: {
                code: "INTERNAL_ERROR",
                message: "Backend service unavailable.",
                details: {},
                request_id: "req_fail123",
              },
            },
            503,
          );
        }
        return baseMock(input, init);
      }),
    );

    render(<App />);

    await waitFor(() => {
      expect(screen.getByRole("alert")).toBeInTheDocument();
    });
    expect(screen.getByText(/Backend service unavailable.*req_fail123/)).toBeInTheDocument();
    expect(screen.getByText("Backend Offline")).toBeInTheDocument();

    failMode = false;
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));

    await waitFor(
      () => {
        expect(screen.getByText("Backend Connected")).toBeInTheDocument();
      },
      { timeout: 5000 },
    );
  });
});
