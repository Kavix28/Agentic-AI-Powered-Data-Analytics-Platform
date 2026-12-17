import { Suspense, lazy, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, Download, Loader2, Play, ShieldAlert } from "lucide-react";
import { toast } from "sonner";
import { AnomalySummary } from "@/components/chat/AnomalySummary";
import { EmptyState } from "@/components/common/EmptyState";
import { ErrorBanner } from "@/components/common/ErrorBanner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useSession } from "@/hooks/useSession";
import { triggerCsvDownload } from "@/lib/exportCsv";
import { formatApiError } from "@/lib/format";
import { apiClient } from "@/services/api";
import type { AnomalyDetectResponse, AnomalyMethod } from "@/types/api";

const LazyPlotlyChart = lazy(() => import("@/components/charts/PlotlyChart"));

function severityVariant(sev: "low" | "medium" | "high") {
  if (sev === "high") return "destructive" as const;
  if (sev === "medium") return "warning" as const;
  return "neutral" as const;
}

export function AnomaliesPage() {
  const { session, datasets } = useSession();
  const sessionId = session?.session_id ?? "";
  const [manualDatasetId, setManualDatasetId] = useState("");
  const [method, setMethod] = useState<AnomalyMethod>("auto");
  const [selectedColumns, setSelectedColumns] = useState<string[]>([]);
  const [iqrMultiplier, setIqrMultiplier] = useState<number>(1.5);
  const [madThreshold, setMadThreshold] = useState<number>(3.5);
  const [contamination, setContamination] = useState<number>(0.05);
  const [viewMode, setViewMode] = useState<string>("unique");
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<AnomalyDetectResponse | null>(null);

  const selectedDatasetId = datasets.some((d) => d.dataset_id === manualDatasetId)
    ? manualDatasetId
    : (datasets[0]?.dataset_id ?? "");

  const activeDataset = useMemo(
    () => datasets.find((d) => d.dataset_id === selectedDatasetId) ?? null,
    [datasets, selectedDatasetId],
  );

  const numericColumns = useMemo(
    () =>
      (activeDataset?.columns ?? []).filter(
        (c) =>
          (c.logical_type === "integer" || c.logical_type === "float") &&
          c.classification !== "identifier",
      ),
    [activeDataset],
  );

  const uniqueRecords = result?.unique_records ?? [];
  const uniqueCount = result?.unique_anomalous_records_count ?? uniqueRecords.length;
  const totalFindingsCount = result?.total_findings_count ?? result?.anomaly_count ?? 0;
  const findingsByMethod = result?.findings_by_method ?? {};
  const findingsByColumn = result?.findings_by_column ?? {};

  const toggleColumn = (colName: string) => {
    setSelectedColumns((prev) =>
      prev.includes(colName) ? prev.filter((c) => c !== colName) : [...prev, colName],
    );
  };

  const handleDetect = async () => {
    if (!sessionId || !selectedDatasetId) return;
    setRunning(true);
    setError(null);
    try {
      const res = await apiClient.detectAnomalies(sessionId, {
        dataset_id: selectedDatasetId,
        method,
        columns: selectedColumns.length > 0 ? selectedColumns : undefined,
        iqr_multiplier: iqrMultiplier,
        mad_threshold: madThreshold,
        contamination,
      });
      setResult(res);
      toast.success(
        `Scanned ${res.total_rows_scanned.toLocaleString()} rows: ${res.unique_anomalous_records_count} unique record(s) (${res.total_findings_count} method finding(s)).`,
      );
    } catch (err) {
      setError(formatApiError(err));
    } finally {
      setRunning(false);
    }
  };

  const handleExportUniqueCsv = () => {
    if (!result || uniqueRecords.length === 0) return;
    const cols = [
      "dataset_id",
      "table_name",
      "row_index",
      "record_id",
      "highest_severity",
      "methods_flagged",
      "columns_flagged",
      "observed_values",
      "reasons",
    ];
    const rows = uniqueRecords.map((rec) => ({
      dataset_id: rec.dataset_id,
      table_name: rec.table_name,
      row_index: rec.row_index,
      record_id: rec.record_id ?? "",
      highest_severity: rec.highest_severity,
      methods_flagged: rec.methods_flagged.join("; "),
      columns_flagged: rec.columns_flagged.join("; "),
      observed_values: JSON.stringify(rec.observed_values),
      reasons: rec.combined_reasons.join(" | "),
    }));
    triggerCsvDownload(`anomalies_${result.table_name}_unique.csv`, cols, rows);
    toast.success("Exported formula-safe unique anomalous records CSV.");
  };

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-xl font-semibold tracking-tight">Anomalies</h2>
        <p className="text-sm text-muted-foreground">
          Run explainable statistical outlier scans using IQR, MAD Modified Z-Score, and seeded
          Isolation Forest with row-level deduplication and sensitivity controls.
        </p>
      </div>

      {datasets.length === 0 ? (
        <EmptyState
          icon={AlertTriangle}
          title="No datasets uploaded"
          description="Upload a CSV dataset in Datasets or load bundled sample data to run explainable statistical anomaly detection."
          action={
            <Link
              to="/datasets"
              className="inline-flex h-8 items-center rounded-lg bg-primary px-3 text-xs font-semibold text-primary-foreground"
            >
              Go to Datasets
            </Link>
          }
        />
      ) : (
        <>
          <Card>
            <CardHeader>
              <CardTitle className="text-base">Run Anomaly Scan</CardTitle>
              <CardDescription>
                Identifier columns are excluded automatically unless explicitly targeted; statistical
                outliers are not assumed to be errors or fraud.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4 text-xs">
              <div className="flex flex-wrap items-end gap-3">
                <div className="space-y-1">
                  <label htmlFor="anom-dataset" className="block font-medium text-muted-foreground">
                    Dataset
                  </label>
                  <select
                    id="anom-dataset"
                    value={selectedDatasetId}
                    onChange={(e) => {
                      setManualDatasetId(e.target.value);
                      setSelectedColumns([]);
                      setResult(null);
                    }}
                    className="h-9 rounded-lg border border-border bg-background px-3 text-xs text-foreground"
                  >
                    {datasets.map((ds) => (
                      <option key={ds.dataset_id} value={ds.dataset_id}>
                        {ds.original_filename} ({ds.table_name})
                      </option>
                    ))}
                  </select>
                </div>

                <div className="space-y-1">
                  <label htmlFor="anom-method" className="block font-medium text-muted-foreground">
                    Detection Method
                  </label>
                  <select
                    id="anom-method"
                    value={method}
                    onChange={(e) => setMethod(e.target.value as AnomalyMethod)}
                    className="h-9 rounded-lg border border-border bg-background px-3 text-xs text-foreground"
                  >
                    <option value="auto">Auto (IQR + MAD + Isolation Forest)</option>
                    <option value="iqr">IQR Fences</option>
                    <option value="mad">MAD Modified Z-Score</option>
                    <option value="isolation_forest">Isolation Forest (Multivariate)</option>
                  </select>
                </div>

                <div className="space-y-1">
                  <label htmlFor="anom-iqr" className="block font-medium text-muted-foreground">
                    IQR Multiplier
                  </label>
                  <input
                    id="anom-iqr"
                    type="number"
                    step={0.1}
                    min={0.5}
                    max={10}
                    value={iqrMultiplier}
                    onChange={(e) =>
                      setIqrMultiplier(Math.min(10, Math.max(0.5, Number(e.target.value) || 1.5)))
                    }
                    className="h-9 w-24 rounded-lg border border-border bg-background px-2.5 text-xs text-foreground tabular-nums"
                  />
                </div>

                <div className="space-y-1">
                  <label htmlFor="anom-mad" className="block font-medium text-muted-foreground">
                    MAD Threshold
                  </label>
                  <input
                    id="anom-mad"
                    type="number"
                    step={0.1}
                    min={1}
                    max={20}
                    value={madThreshold}
                    onChange={(e) =>
                      setMadThreshold(Math.min(20, Math.max(1, Number(e.target.value) || 3.5)))
                    }
                    className="h-9 w-24 rounded-lg border border-border bg-background px-2.5 text-xs text-foreground tabular-nums"
                  />
                </div>

                <div className="space-y-1">
                  <label htmlFor="anom-contam" className="block font-medium text-muted-foreground">
                    IF Contamination
                  </label>
                  <input
                    id="anom-contam"
                    type="number"
                    step={0.01}
                    min={0.01}
                    max={0.4}
                    value={contamination}
                    onChange={(e) =>
                      setContamination(Math.min(0.4, Math.max(0.01, Number(e.target.value) || 0.05)))
                    }
                    className="h-9 w-24 rounded-lg border border-border bg-background px-2.5 text-xs text-foreground tabular-nums"
                  />
                </div>

                <Button disabled={running || !selectedDatasetId} onClick={() => void handleDetect()}>
                  {running ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <Play className="h-4 w-4" />
                  )}
                  {running ? "Scanning..." : "Detect Anomalies"}
                </Button>
              </div>

              {numericColumns.length > 0 && (
                <div className="space-y-1.5 border-t border-border pt-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-medium text-muted-foreground">
                      Numeric Columns ({selectedColumns.length === 0 ? "All Auto-Selected" : `${selectedColumns.length} Selected`})
                    </span>
                    {selectedColumns.length > 0 && (
                      <button
                        type="button"
                        onClick={() => setSelectedColumns([])}
                        className="text-[11px] font-medium text-teal-600 hover:underline dark:text-teal-400"
                      >
                        Reset to All Numeric Columns
                      </button>
                    )}
                  </div>
                  <div className="flex flex-wrap gap-2">
                    {numericColumns.map((col) => {
                      const checked = selectedColumns.includes(col.column_name);
                      return (
                        <label
                          key={col.column_name}
                          className={`inline-flex cursor-pointer items-center gap-1.5 rounded-lg border px-2.5 py-1 text-[11px] ${
                            checked
                              ? "border-teal-500 bg-teal-500/15 font-medium text-foreground"
                              : "border-border bg-background text-muted-foreground"
                          }`}
                        >
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={() => toggleColumn(col.column_name)}
                            className="accent-teal-500"
                          />
                          <span className="font-mono">{col.original_name}</span>
                        </label>
                      );
                    })}
                  </div>
                </div>
              )}
            </CardContent>
          </Card>

          {error && <ErrorBanner title="Anomaly scan failed" message={error} />}

          {result && (
            <div className="space-y-4">
              {/* Distinct counts & notice */}
              <Card>
                <CardContent className="space-y-3 p-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap gap-2 text-xs">
                      <Badge variant="neutral" className="tabular-nums">
                        Rows Scanned: {result.total_rows_scanned.toLocaleString()}
                      </Badge>
                      <Badge
                        variant={uniqueCount > 0 ? "warning" : "success"}
                        className="tabular-nums"
                      >
                        Unique Anomalous Records: {uniqueCount}
                      </Badge>
                      <Badge variant="secondary" className="tabular-nums">
                        Total Method Findings: {totalFindingsCount}
                      </Badge>
                    </div>

                    {uniqueRecords.length > 0 && (
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={handleExportUniqueCsv}
                      >
                        <Download className="h-3.5 w-3.5" />
                        Export CSV
                      </Button>
                    )}
                  </div>

                  {(Object.keys(findingsByMethod).length > 0 ||
                    Object.keys(findingsByColumn).length > 0) && (
                    <div className="flex flex-wrap gap-2 text-[11px] text-muted-foreground">
                      {Object.entries(findingsByMethod).map(([m, count]) => (
                        <Badge key={`m-${m}`} variant="neutral">
                          {m}: {count} finding(s)
                        </Badge>
                      ))}
                      {Object.entries(findingsByColumn).map(([col, count]) => (
                        <Badge key={`c-${col}`} variant="neutral">
                          {col}: {count} finding(s)
                        </Badge>
                      ))}
                    </div>
                  )}

                  <div className="flex items-start gap-2 rounded-lg border border-border bg-muted/30 px-3 py-2 text-xs text-muted-foreground">
                    <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-500" />
                    <span>{result.non_error_notice}</span>
                  </div>

                  {result.warnings.map((w, idx) => (
                    <p key={idx} className="text-xs text-amber-600 dark:text-amber-400">
                      {w}
                    </p>
                  ))}
                </CardContent>
              </Card>

              {result.method_summaries.length > 0 && (
                <div className="grid gap-3 md:grid-cols-3">
                  {result.method_summaries.map((sum) => (
                    <Card key={sum.method}>
                      <CardContent className="space-y-1.5 p-4 text-xs">
                        <p className="font-semibold uppercase text-foreground">{sum.method}</p>
                        <p className="text-muted-foreground">
                          Columns: {sum.columns_evaluated.join(", ") || "None"}
                        </p>
                        {Object.keys(sum.skipped_columns).length > 0 && (
                          <p className="text-[11px] text-amber-600 dark:text-amber-400">
                            Skipped: {Object.keys(sum.skipped_columns).join(", ")}
                          </p>
                        )}
                        {sum.notes.map((n, i) => (
                          <p key={i} className="text-[11px] text-muted-foreground">
                            {n}
                          </p>
                        ))}
                      </CardContent>
                    </Card>
                  ))}
                </div>
              )}

              {result.charts.map((chart, idx) => (
                <Suspense
                  key={idx}
                  fallback={
                    <div className="h-72 animate-pulse rounded-xl border border-border bg-muted/50" />
                  }
                >
                  <LazyPlotlyChart spec={chart} />
                </Suspense>
              ))}

              <Tabs value={viewMode} onValueChange={setViewMode}>
                <TabsList>
                  <TabsTrigger value="unique">
                    Unique Anomalous Records ({uniqueCount})
                  </TabsTrigger>
                  <TabsTrigger value="findings">
                    Method Findings ({totalFindingsCount})
                  </TabsTrigger>
                </TabsList>

                <TabsContent value="unique" className="space-y-2.5">
                  {uniqueRecords.length === 0 ? (
                    <Card>
                      <CardContent className="p-4 text-xs text-muted-foreground">
                        No records exceeded the configured statistical thresholds.
                      </CardContent>
                    </Card>
                  ) : (
                    uniqueRecords.map((rec) => (
                      <Card key={`${rec.dataset_id}-${rec.row_index}`}>
                        <CardContent className="space-y-2 p-3.5 text-xs">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <Badge variant={severityVariant(rec.highest_severity)}>
                                {rec.highest_severity}
                              </Badge>
                              <span className="font-mono font-semibold text-foreground">
                                {rec.record_id
                                  ? `${rec.record_id} (row ${rec.row_index})`
                                  : `row ${rec.row_index}`}
                              </span>
                              <span className="text-muted-foreground">•</span>
                              <span className="text-muted-foreground">
                                Flagged in: {rec.columns_flagged.join(", ")}
                              </span>
                            </div>
                            <div className="flex flex-wrap gap-1">
                              {rec.methods_flagged.map((m) => (
                                <Badge key={m} variant="secondary">
                                  {m}
                                </Badge>
                              ))}
                            </div>
                          </div>

                          <div className="flex flex-wrap gap-2 font-mono text-[11px] text-foreground">
                            {Object.entries(rec.observed_values).map(([col, val]) => (
                              <span key={col} className="rounded bg-muted px-1.5 py-0.5">
                                {col}={String(val)}
                              </span>
                            ))}
                          </div>

                          <ul className="space-y-1 text-muted-foreground">
                            {rec.combined_reasons.map((reason, idx) => (
                              <li key={idx}>• {reason}</li>
                            ))}
                          </ul>
                        </CardContent>
                      </Card>
                    ))
                  )}
                </TabsContent>

                <TabsContent value="findings">
                  <AnomalySummary findings={result.findings} />
                </TabsContent>
              </Tabs>
            </div>
          )}
        </>
      )}
    </div>
  );
}
