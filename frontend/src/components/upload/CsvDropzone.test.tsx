import { MemoryRouter } from "react-router-dom";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { CsvDropzone } from "@/components/upload/CsvDropzone";
import { SessionProvider } from "@/context/SessionContext";

const SESSION_ID = "sess_upload0123456789abcdef0123456";

function jsonRes(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  window.sessionStorage.clear();
});

function setupMockFetch(handlers?: {
  onUpload?: () => Response;
}) {
  window.sessionStorage.setItem("datalens-session-id", SESSION_ID);
  return vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = (init?.method ?? "GET").toUpperCase();
    if (url.endsWith("/api/v1/health")) {
      return jsonRes({
        status: "ok",
        app_name: "DataLens AI",
        environment: "test",
        version: "0.1.0",
        llm_provider: "mock",
        llm_model: "deterministic-mock",
        llm_configured: true,
        llm_status_reason: null,
        sqlite_ok: true,
        schema_version: 3,
        max_upload_size_mb: 1,
        max_files_per_session: 10,
      });
    }
    if (url.endsWith("/api/v1/ready")) {
      return jsonRes({ status: "ready", sqlite_ok: true, schema_version: 3, upload_dir_writable: true });
    }
    if (url.endsWith("/api/v1/providers/status")) {
      return jsonRes({
        provider: "mock",
        model: "deterministic-mock",
        configured: true,
        available: true,
        reason: null,
        privacy_mode: "local",
      });
    }
    if (url.endsWith(`/api/v1/sessions/${SESSION_ID}`)) {
      return jsonRes({
        session_id: SESSION_ID,
        created_at: "2026-12-16T00:00:00Z",
        updated_at: "2026-12-16T00:00:00Z",
        expires_at: "2026-12-17T00:00:00Z",
        last_active_dataset_id: null,
        dataset_count: 0,
        message_count: 0,
      });
    }
    if (url.endsWith(`/api/v1/sessions/${SESSION_ID}/datasets`) && method === "GET") {
      return jsonRes({ datasets: [] });
    }
    if (url.endsWith(`/api/v1/sessions/${SESSION_ID}/datasets`) && method === "POST") {
      return handlers?.onUpload
        ? handlers.onUpload()
        : jsonRes(
            {
              upload_mode: "partial_success",
              uploaded: [
                {
                  dataset_id: "ds_1",
                  session_id: SESSION_ID,
                  original_filename: "sales.csv",
                  table_name: "sales",
                  file_size_bytes: 120,
                  sha256: "hash1",
                  row_count: 5,
                  column_count: 2,
                  missing_value_count: 0,
                  duplicate_row_count: 0,
                  quality_score: 100,
                  processing_status: "ready",
                  normalization_notes: [],
                  created_at: "2026-12-16T00:00:00Z",
                  columns: [],
                  preview_rows: [],
                  suggested_questions: ["Summarize this dataset."],
                },
              ],
              failed: [],
              detected_relationships: [],
            },
            201,
          );
    }
    if (url.includes("/relationships")) return jsonRes({ relationships: [] });
    if (url.startsWith("/sample-data/")) {
      return new Response("a,b\n1,2\n", { status: 200, headers: { "Content-Type": "text/csv" } });
    }
    return jsonRes({}, 404);
  });
}

function renderDropzone() {
  return render(
    <MemoryRouter>
      <SessionProvider>
        <CsvDropzone />
      </SessionProvider>
    </MemoryRouter>,
  );
}

describe("CsvDropzone", () => {
  it("validates invalid extensions, empty files, oversized files, and uploads valid multiple CSVs", async () => {
    const fetchMock = setupMockFetch();
    vi.stubGlobal("fetch", fetchMock);
    renderDropzone();

    await waitFor(() => expect(screen.getByText(/Max 1 MB per file/i)).toBeInTheDocument());

    const input = screen.getByLabelText("Select CSV files") as HTMLInputElement;
    const badExt = new File(["hello"], "notes.txt", { type: "text/plain" });
    const emptyCsv = new File([], "empty.csv", { type: "text/csv" });
    const hugeCsv = new File([new Uint8Array(1024 * 1024 + 10)], "huge.csv", { type: "text/csv" });
    const validCsv1 = new File(["id,val\n1,10\n"], "sales.csv", { type: "text/csv" });
    const validCsv2 = new File(["id,name\n1,Alpha\n"], "customers.csv", { type: "text/csv" });

    fireEvent.change(input, { target: { files: [badExt, emptyCsv, hugeCsv, validCsv1, validCsv2] } });

    expect(screen.getByText(/Unsupported file type: only .csv/i)).toBeInTheDocument();
    expect(screen.getByText(/Empty dataset: CSV file contains 0 bytes/i)).toBeInTheDocument();
    expect(screen.getByText(/File too large: exceeds configured 1 MB limit/i)).toBeInTheDocument();

    const uploadBtn = screen.getByRole("button", { name: "Upload 2 Valid Files" });
    fireEvent.click(uploadBtn);

    await waitFor(() => {
      expect(screen.getByText(/1 dataset\(s\) ready in workspace/i)).toBeInTheDocument();
    });
    expect(screen.getByText("Summarize this dataset.")).toBeInTheDocument();
  });

  it("handles partial-success uploads, server failure banners, and Try sample data", async () => {
    let callNum = 0;
    const fetchMock = setupMockFetch({
      onUpload: () => {
        callNum += 1;
        if (callNum === 1) {
          return jsonRes(
            {
              upload_mode: "partial_success",
              uploaded: [
                {
                  dataset_id: "ds_ok",
                  session_id: SESSION_ID,
                  original_filename: "good.csv",
                  table_name: "good",
                  file_size_bytes: 50,
                  sha256: "h1",
                  row_count: 2,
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
              failed: [
                { filename: "broken.csv", code: "INVALID_CSV", message: "Inconsistent column count on row 2." },
              ],
              detected_relationships: [],
            },
            201,
          );
        }
        return jsonRes(
          {
            error: {
              code: "DUPLICATE_DATASET",
              message: "Identical dataset content already exists.",
              details: {},
              request_id: "req_dup",
            },
          },
          409,
        );
      },
    });
    vi.stubGlobal("fetch", fetchMock);
    renderDropzone();

    await waitFor(() => expect(screen.getByRole("button", { name: /Try sample data/i })).toBeEnabled());

    const input = screen.getByLabelText("Select CSV files") as HTMLInputElement;
    const f1 = new File(["a,b\n1,2\n"], "good.csv", { type: "text/csv" });
    const f2 = new File(["a,b\n1\n"], "broken.csv", { type: "text/csv" });
    fireEvent.change(input, { target: { files: [f1, f2] } });
    fireEvent.click(screen.getByRole("button", { name: "Upload 2 Valid Files" }));

    await waitFor(() => {
      expect(screen.getByText(/Inconsistent column count on row 2/i)).toBeInTheDocument();
    });

    // Server 409 error on Try sample data shows clear banner
    fireEvent.click(screen.getByRole("button", { name: /Try sample data/i }));
    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(/Identical dataset content already exists/i);
    });
  });
});
