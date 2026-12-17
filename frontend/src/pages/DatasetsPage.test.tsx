import { MemoryRouter } from "react-router-dom";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { SessionProvider } from "@/context/SessionContext";
import { DatasetsPage } from "@/pages/DatasetsPage";

const SESSION_ID = "sess_ds0123456789abcdef0123456789";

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

describe("DatasetsPage Explorer", () => {
  it("renders datasets and switches through Preview, Schema, Statistics, Quality, and Relationships tabs", async () => {
    window.sessionStorage.setItem("datalens-session-id", SESSION_ID);
    const confirmSpy = vi.fn();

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
            llm_provider: "mock",
            llm_model: "deterministic-mock",
            llm_configured: true,
            llm_status_reason: null,
            sqlite_ok: true,
            schema_version: 3,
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
            last_active_dataset_id: "ds_sales",
            dataset_count: 1,
            message_count: 0,
          });
        }
        if (url.endsWith(`/api/v1/sessions/${SESSION_ID}/datasets`)) {
          return jsonRes({
            datasets: [
              {
                dataset_id: "ds_sales",
                session_id: SESSION_ID,
                original_filename: "sales.csv",
                table_name: "sales",
                file_size_bytes: 11613,
                sha256: "abc",
                row_count: 158,
                column_count: 3,
                missing_value_count: 2,
                duplicate_row_count: 0,
                quality_score: 94.0,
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
        if (url.includes("/preview?")) {
          return jsonRes({
            dataset_id: "ds_sales",
            table_name: "sales",
            columns: ["region", "revenue", "legacy_date"],
            rows: [{ region: "North", revenue: 215956.2, legacy_date: null }],
            total_rows: 158,
            limit: 50,
            offset: url.includes("offset=50") ? 50 : 0,
          });
        }
        if (url.endsWith("/schema")) {
          return jsonRes({
            dataset_id: "ds_sales",
            table_name: "sales",
            original_filename: "sales.csv",
            columns: [
              {
                column_id: "c1",
                ordinal_position: 0,
                original_name: "Legacy Date",
                column_name: "legacy_date",
                logical_type: "string",
                physical_type: "VARCHAR",
                classification: "categorical",
                nullable: true,
                missing_count: 1,
                missing_pct: 0.6,
                unique_count: 10,
                sample_values: ["01/02/2025"],
                ambiguous_date_format: true,
              },
            ],
            identifier_mapping: { "Legacy Date": "legacy_date" },
          });
        }
        if (url.endsWith("/profile")) {
          return jsonRes({
            dataset_id: "ds_sales",
            table_name: "sales",
            row_count: 158,
            column_count: 2,
            missing_value_count: 1,
            duplicate_row_count: 0,
            quality_score: 94.0,
            normalization_notes: [],
            column_profiles: [
              {
                column_name: "revenue",
                original_name: "revenue",
                logical_type: "float",
                classification: "numeric",
                numeric_stats: {
                  count: 158,
                  min: 10.5,
                  max: 54720.0,
                  mean: 1832.86,
                  median: 900.0,
                  std: 4500.0,
                  sum: 289592.3,
                  q25: 400.0,
                  q50: 900.0,
                  q75: 1900.0,
                  missing_pct: 0.0,
                },
                categorical_stats: null,
                temporal_stats: null,
              },
              {
                column_name: "region",
                original_name: "region",
                logical_type: "string",
                classification: "categorical",
                numeric_stats: null,
                categorical_stats: {
                  unique_count: 4,
                  cardinality_ratio: 0.025,
                  top_categories: [{ value: "North", count: 85, pct: 53.8 }],
                  missing_pct: 0.0,
                },
                temporal_stats: null,
              },
            ],
          });
        }
        if (url.endsWith("/quality")) {
          return jsonRes({
            dataset_id: "ds_sales",
            table_name: "sales",
            quality_score: 94.0,
            breakdown: { score: 94.0, formula: "100 - penalties", penalties: { missing: 6.0 } },
            missing_cell_count: 2,
            duplicate_row_count: 0,
            findings: [
              {
                check_id: "missing_values",
                severity: "warning",
                dataset_id: "ds_sales",
                table_name: "sales",
                column_name: "legacy_date",
                affected_rows: 2,
                affected_pct: 1.3,
                explanation: "Contains missing values.",
                remediation: "Review missing dates before filtering.",
              },
            ],
          });
        }
        if (url.endsWith(`/api/v1/sessions/${SESSION_ID}/relationships`) && method === "GET") {
          return jsonRes({
            relationships: [
              {
                relationship_id: "rel_m2m",
                session_id: SESSION_ID,
                left_dataset_id: "ds_sales",
                left_table: "sales",
                left_column: "region",
                right_dataset_id: "ds_cust",
                right_table: "customers",
                right_column: "region",
                cardinality: "many_to_many",
                match_ratio: 1.0,
                confidence_score: 0.55,
                confirmed: false,
                evidence: ["Matched 4 distinct region strings."],
                join_risks: ["Potential many-to-many join may multiply rows unexpectedly."],
                created_at: "2026-12-16T00:00:00Z",
              },
            ],
          });
        }
        if (url.endsWith(`/api/v1/sessions/${SESSION_ID}/relationships`) && method === "POST") {
          confirmSpy(JSON.parse(String(init?.body ?? "{}")));
          return jsonRes({
            relationship_id: "rel_m2m",
            session_id: SESSION_ID,
            left_dataset_id: "ds_sales",
            left_table: "sales",
            left_column: "region",
            right_dataset_id: "ds_cust",
            right_table: "customers",
            right_column: "region",
            cardinality: "many_to_many",
            match_ratio: 1.0,
            confidence_score: 0.55,
            confirmed: true,
            evidence: [],
            join_risks: [],
            created_at: "2026-12-16T00:00:00Z",
          });
        }
        return jsonRes({}, 404);
      }),
    );

    render(
      <MemoryRouter>
        <SessionProvider>
          <DatasetsPage />
        </SessionProvider>
      </MemoryRouter>,
    );

    await waitFor(() => expect(screen.getByText("Registered Datasets (1)")).toBeInTheDocument());
    await waitFor(() => expect(screen.getByText("215,956.2")).toBeInTheDocument());
    expect(screen.getByText(/not full-dataset client filtering/i)).toBeInTheDocument();

    // Schema tab
    fireEvent.click(screen.getByRole("tab", { name: "Schema" }));
    await waitFor(() => expect(screen.getByText("Ambiguous date kept as VARCHAR")).toBeInTheDocument());

    // Statistics tab
    fireEvent.click(screen.getByRole("tab", { name: "Statistics" }));
    await waitFor(() => expect(screen.getByText("10.5 / 54,720")).toBeInTheDocument());
    expect(screen.getByText("85 (53.8%)")).toBeInTheDocument();

    // Data Quality tab
    fireEvent.click(screen.getByRole("tab", { name: "Data Quality" }));
    await waitFor(() => expect(screen.getByText("Contains missing values.")).toBeInTheDocument());

    // Relationships tab -> risk warning + explicit user confirm action
    fireEvent.click(screen.getByRole("tab", { name: /Relationships/i }));
    await waitFor(() =>
      expect(screen.getByText(/Potential many-to-many join may multiply rows/i)).toBeInTheDocument(),
    );
    fireEvent.click(screen.getByRole("button", { name: "Confirm Join" }));
    await waitFor(() => expect(confirmSpy).toHaveBeenCalledWith(expect.objectContaining({ confirmed: true })));
  });
});
