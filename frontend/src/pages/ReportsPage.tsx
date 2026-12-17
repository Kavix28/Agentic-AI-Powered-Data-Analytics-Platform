import { useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import {
  CheckCircle2,
  Download,
  FileText,
  Loader2,
  Plus,
  Trash2,
} from "lucide-react";
import { toast } from "sonner";
import { ResultTable } from "@/components/chat/ResultTable";
import { CodePanel } from "@/components/common/CodePanel";
import { EmptyState } from "@/components/common/EmptyState";
import { ErrorBanner } from "@/components/common/ErrorBanner";
import { SafeMarkdown } from "@/components/common/SafeMarkdown";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useSession } from "@/hooks/useSession";
import { formatApiError, formatBytes, formatDateTime } from "@/lib/format";
import { apiClient } from "@/services/api";
import type { ReportArtifactSummary, ReportFormat, ReportSectionKey } from "@/types/api";

const REPORT_SECTION_OPTIONS: Array<{ key: ReportSectionKey; label: string }> = [
  { key: "executive_summary", label: "Executive Summary" },
  { key: "dataset_overview", label: "Dataset Overview" },
  { key: "kpis", label: "KPIs" },
  { key: "insights", label: "Insights" },
  { key: "charts", label: "Charts" },
  { key: "tables", label: "Result Tables" },
  { key: "anomalies", label: "Anomalies" },
  { key: "quality", label: "Data Quality" },
  { key: "methodology", label: "Methodology" },
  { key: "sql", label: "Validated SQL" },
  { key: "assumptions_limitations", label: "Assumptions & Limitations" },
];

export function ReportsPage() {
  const queryClient = useQueryClient();
  const { session, datasets } = useSession();
  const sessionId = session?.session_id ?? "";

  const [title, setTitle] = useState("DataLens AI Analytical Report");
  const [format, setFormat] = useState<ReportFormat>("pdf");
  const [manualDatasetIds, setManualDatasetIds] = useState<string[] | null>(null);
  const [selectedAnalysisIds, setSelectedAnalysisIds] = useState<string[]>([]);
  const [selectedDashboardId, setSelectedDashboardId] = useState<string>("");
  const [includeQuality, setIncludeQuality] = useState(true);
  const [includeAnomalies, setIncludeAnomalies] = useState(true);
  const [selectedSections, setSelectedSections] = useState<ReportSectionKey[]>(
    REPORT_SECTION_OPTIONS.map((o) => o.key),
  );
  const [creating, setCreating] = useState(false);
  const [downloadingId, setDownloadingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [activeReport, setActiveReport] = useState<ReportArtifactSummary | null>(null);
  const [previewTab, setPreviewTab] = useState("markdown");

  const selectedDatasetIds = useMemo(() => {
    const valid = new Set(datasets.map((d) => d.dataset_id));
    if (manualDatasetIds !== null) {
      const kept = manualDatasetIds.filter((id) => valid.has(id));
      if (kept.length > 0 || manualDatasetIds.length === 0) return kept;
    }
    return datasets.map((d) => d.dataset_id);
  }, [datasets, manualDatasetIds]);

  const reportsQuery = useQuery({
    queryKey: ["reports", sessionId],
    queryFn: async () => {
      const res = await apiClient.listReports(sessionId);
      return res.reports;
    },
    enabled: Boolean(sessionId),
    retry: false,
  });

  const messagesQuery = useQuery({
    queryKey: ["messages", sessionId],
    queryFn: () => apiClient.listMessages(sessionId, 50, 0),
    enabled: Boolean(sessionId),
    retry: false,
  });

  const dashboardsQuery = useQuery({
    queryKey: ["dashboards", sessionId],
    queryFn: async () => {
      try {
        return (await apiClient.listDashboards(sessionId)).dashboards;
      } catch {
        return [];
      }
    },
    enabled: Boolean(sessionId && datasets.length > 0),
    retry: false,
  });

  const completedAnalyses = useMemo(
    () =>
      (messagesQuery.data?.messages ?? []).filter(
        (m) => m.role === "assistant" && Boolean(m.analysis_id) && Boolean(m.response),
      ),
    [messagesQuery.data],
  );

  const toggleId = (list: string[], value: string, setter: (v: string[]) => void) => {
    setter(list.includes(value) ? list.filter((item) => item !== value) : [...list, value]);
  };

  const toggleSection = (key: ReportSectionKey) => {
    setSelectedSections((prev) =>
      prev.includes(key) ? prev.filter((item) => item !== key) : [...prev, key],
    );
  };

  const handleGenerate = async () => {
    if (!sessionId) return;
    setCreating(true);
    setError(null);
    try {
      const created = await apiClient.createReport(sessionId, {
        title: title.trim() || "DataLens AI Analytical Report",
        format,
        dataset_ids: selectedDatasetIds,
        analysis_ids: selectedAnalysisIds,
        dashboard_id: selectedDashboardId || null,
        include_quality: includeQuality,
        include_anomalies: includeAnomalies,
        sections: selectedSections,
      });
      setActiveReport(created);
      await queryClient.invalidateQueries({ queryKey: ["reports", sessionId] });
      toast.success(`Compiled ${created.format.toUpperCase()} report (${formatBytes(created.size_bytes)}).`);
    } catch (err) {
      const msg = formatApiError(err);
      setError(msg);
      toast.error(msg);
    } finally {
      setCreating(false);
    }
  };

  const handleLoadReport = async (reportId: string) => {
    if (!sessionId) return;
    try {
      const full = await apiClient.getReport(sessionId, reportId);
      setActiveReport(full);
    } catch (err) {
      toast.error(formatApiError(err));
    }
  };

  const handleDownload = async (report: ReportArtifactSummary) => {
    if (!sessionId) return;
    setDownloadingId(report.report_id);
    try {
      const blob = await apiClient.downloadReportBlob(sessionId, report.report_id);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = report.safe_filename;
      link.rel = "noopener noreferrer";
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      URL.revokeObjectURL(url);
      toast.success(`Downloaded '${report.safe_filename}'.`);
    } catch (err) {
      toast.error(formatApiError(err));
    } finally {
      setDownloadingId(null);
    }
  };

  const handleDelete = async (reportId: string) => {
    if (!sessionId) return;
    try {
      await apiClient.deleteReport(sessionId, reportId);
      if (activeReport?.report_id === reportId) {
        setActiveReport(null);
      }
      await queryClient.invalidateQueries({ queryKey: ["reports", sessionId] });
      toast.success("Deleted report artifact.");
    } catch (err) {
      toast.error(formatApiError(err));
    }
  };

  const canCreate =
    datasets.length > 0 &&
    (selectedDatasetIds.length > 0 || selectedAnalysisIds.length > 0 || Boolean(selectedDashboardId));

  const savedReports = reportsQuery.data ?? [];

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-xl font-semibold tracking-tight">Reports</h2>
        <p className="text-sm text-muted-foreground">
          Deterministically compile session-scoped PDF, Markdown, self-contained HTML, and
          formula-safe CSV analytical reports from verified artifacts.
        </p>
      </div>

      {datasets.length === 0 ? (
        <EmptyState
          icon={FileText}
          title="No analytical artifacts available"
          description="Upload CSV datasets, generate a dashboard, or run analyses in the AI Analyst workspace before compiling a report."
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
        <div className="space-y-5">
          {/* Report Builder */}
          <Card>
            <CardHeader>
              <CardTitle className="text-base">Create Analytical Report</CardTitle>
              <CardDescription>
                Assembled deterministically from verified datasets, dashboards, analyses, quality
                diagnostics, and anomaly detections — zero secondary LLM calls.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4 text-xs">
              <div className="grid gap-3 sm:grid-cols-3">
                <label className="space-y-1 sm:col-span-2">
                  <span className="block font-medium text-muted-foreground">Report Title</span>
                  <input
                    type="text"
                    value={title}
                    maxLength={140}
                    onChange={(e) => setTitle(e.target.value)}
                    placeholder="Executive Revenue & Quality Report"
                    className="h-9 w-full rounded-lg border border-border bg-background px-3 text-xs text-foreground"
                  />
                </label>

                <label className="space-y-1">
                  <span className="block font-medium text-muted-foreground">Export Format</span>
                  <select
                    aria-label="Export format"
                    value={format}
                    onChange={(e) => setFormat(e.target.value as ReportFormat)}
                    className="h-9 w-full rounded-lg border border-border bg-background px-3 text-xs text-foreground"
                  >
                    <option value="pdf">PDF Analytical Report (.pdf)</option>
                    <option value="markdown">Markdown Document (.md)</option>
                    <option value="html">Self-Contained HTML (.html)</option>
                    <option value="csv">Formula-Safe CSV Results (.csv)</option>
                  </select>
                </label>
              </div>

              {/* Source Datasets */}
              <div className="space-y-1.5">
                <span className="block font-medium text-muted-foreground">Source Datasets</span>
                <div className="flex flex-wrap gap-2">
                  {datasets.map((ds) => {
                    const checked = selectedDatasetIds.includes(ds.dataset_id);
                    return (
                      <button
                        key={ds.dataset_id}
                        type="button"
                        onClick={() =>
                          toggleId(selectedDatasetIds, ds.dataset_id, setManualDatasetIds)
                        }
                        className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs ${
                          checked
                            ? "border-teal-500 bg-teal-500/15 font-medium text-teal-700 dark:text-teal-300"
                            : "border-border bg-background text-muted-foreground"
                        }`}
                      >
                        {checked && <CheckCircle2 className="h-3 w-3" />}
                        <span className="font-mono">{ds.table_name}</span>
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* Optional Dashboard & Analyses */}
              <div className="grid gap-3 sm:grid-cols-2">
                <label className="space-y-1">
                  <span className="block font-medium text-muted-foreground">
                    Include Saved Dashboard (Optional)
                  </span>
                  <select
                    aria-label="Include dashboard"
                    value={selectedDashboardId}
                    onChange={(e) => setSelectedDashboardId(e.target.value)}
                    className="h-9 w-full rounded-lg border border-border bg-background px-3 text-xs text-foreground"
                  >
                    <option value="">None</option>
                    {(dashboardsQuery.data ?? []).map((dash) => (
                      <option key={dash.dashboard_id} value={dash.dashboard_id}>
                        {dash.title} ({dash.widgets.length} widgets)
                      </option>
                    ))}
                  </select>
                </label>

                <div className="space-y-1">
                  <span className="block font-medium text-muted-foreground">Additional Scopes</span>
                  <div className="flex flex-wrap gap-3 pt-1.5">
                    <label className="inline-flex cursor-pointer items-center gap-1.5">
                      <input
                        type="checkbox"
                        checked={includeQuality}
                        onChange={(e) => setIncludeQuality(e.target.checked)}
                        className="accent-teal-500"
                      />
                      <span>Include Data Quality Findings</span>
                    </label>
                    <label className="inline-flex cursor-pointer items-center gap-1.5">
                      <input
                        type="checkbox"
                        checked={includeAnomalies}
                        onChange={(e) => setIncludeAnomalies(e.target.checked)}
                        className="accent-teal-500"
                      />
                      <span>Run Anomaly Summary</span>
                    </label>
                  </div>
                </div>
              </div>

              {completedAnalyses.length > 0 && (
                <div className="space-y-1.5">
                  <span className="block font-medium text-muted-foreground">
                    Include Completed AI Analyses ({completedAnalyses.length} available)
                  </span>
                  <div className="flex flex-wrap gap-2">
                    {completedAnalyses.map((msg) => {
                      const aid = msg.analysis_id!;
                      const checked = selectedAnalysisIds.includes(aid);
                      return (
                        <button
                          key={aid}
                          type="button"
                          onClick={() => toggleId(selectedAnalysisIds, aid, setSelectedAnalysisIds)}
                          className={`inline-flex max-w-xs items-center gap-1.5 truncate rounded-lg border px-2.5 py-1 text-left text-[11px] ${
                            checked
                              ? "border-indigo-500 bg-indigo-500/15 font-medium text-indigo-700 dark:text-indigo-300"
                              : "border-border bg-background text-muted-foreground"
                          }`}
                        >
                          {checked && <CheckCircle2 className="h-3 w-3 shrink-0" />}
                          <span className="truncate">{msg.response?.answer ?? aid}</span>
                        </button>
                      );
                    })}
                  </div>
                </div>
              )}

              {/* Sections */}
              <div className="space-y-1.5">
                <span className="block font-medium text-muted-foreground">Report Sections</span>
                <div className="flex flex-wrap gap-1.5">
                  {REPORT_SECTION_OPTIONS.map((sec) => {
                    const checked = selectedSections.includes(sec.key);
                    return (
                      <label
                        key={sec.key}
                        className={`inline-flex cursor-pointer items-center gap-1.5 rounded-lg border px-2 py-1 text-[11px] ${
                          checked
                            ? "border-teal-500 bg-teal-500/10 text-foreground"
                            : "border-border bg-background text-muted-foreground"
                        }`}
                      >
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => toggleSection(sec.key)}
                          className="accent-teal-500"
                        />
                        {sec.label}
                      </label>
                    );
                  })}
                </div>
              </div>

              <Button
                type="button"
                disabled={creating || !canCreate || selectedSections.length === 0}
                onClick={() => void handleGenerate()}
              >
                {creating ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <Plus className="h-4 w-4" />
                )}
                {creating ? "Compiling Report..." : "Compile & Save Report"}
              </Button>
            </CardContent>
          </Card>

          {error && <ErrorBanner title="Report generation failed" message={error} />}

          {/* Active Report Preview */}
          {activeReport && (
            <Card>
              <CardHeader>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <CardTitle className="text-base">{activeReport.title}</CardTitle>
                    <CardDescription className="text-[11px] tabular-nums">
                      Format: {activeReport.format.toUpperCase()} •{" "}
                      {formatBytes(activeReport.size_bytes)} • {activeReport.chart_count} chart(s) •{" "}
                      {activeReport.row_count} exported row(s) • Compiled in{" "}
                      {activeReport.generation_ms} ms
                    </CardDescription>
                  </div>
                  <div className="flex items-center gap-2">
                    <Button
                      type="button"
                      size="sm"
                      disabled={downloadingId === activeReport.report_id}
                      onClick={() => void handleDownload(activeReport)}
                    >
                      {downloadingId === activeReport.report_id ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <Download className="h-3.5 w-3.5" />
                      )}
                      Download {activeReport.format.toUpperCase()}
                    </Button>
                  </div>
                </div>
              </CardHeader>
              <CardContent className="space-y-4">
                <Tabs value={previewTab} onValueChange={setPreviewTab}>
                  <TabsList>
                    <TabsTrigger value="markdown">Report Preview</TabsTrigger>
                    <TabsTrigger value="structured">Structured Sections</TabsTrigger>
                  </TabsList>

                  <TabsContent value="markdown" className="rounded-xl border border-border bg-muted/20 p-4">
                    {activeReport.markdown_preview ? (
                      <SafeMarkdown
                        content={activeReport.markdown_preview}
                        className="text-xs text-foreground"
                      />
                    ) : (
                      <p className="text-xs text-muted-foreground">
                        Markdown preview is unavailable for this report; use Download to open the
                        compiled artifact.
                      </p>
                    )}
                  </TabsContent>

                  <TabsContent value="structured" className="space-y-4 text-xs">
                    {activeReport.preview ? (
                      <>
                        <div className="rounded-lg border border-border bg-background p-3">
                          <p className="font-semibold text-foreground">Executive Summary</p>
                          <p className="mt-1 whitespace-pre-wrap text-muted-foreground">
                            {activeReport.preview.executive_summary}
                          </p>
                        </div>

                        {activeReport.preview.kpis.length > 0 && (
                          <div className="grid gap-2 sm:grid-cols-3">
                            {activeReport.preview.kpis.map((kpi, idx) => (
                              <div
                                key={idx}
                                className="rounded-lg border border-border bg-muted/20 p-3"
                              >
                                <p className="text-[11px] text-muted-foreground">
                                  {String(kpi.title ?? "")}
                                </p>
                                <p className="mt-1 text-base font-bold text-foreground">
                                  {String(kpi.value ?? "")}
                                </p>
                              </div>
                            ))}
                          </div>
                        )}

                        {activeReport.preview.tables.map((tbl, tIdx) => (
                          <ResultTable
                            key={tIdx}
                            columns={tbl.columns}
                            rows={tbl.rows}
                            filenamePrefix={`report_table_${tIdx + 1}`}
                          />
                        ))}

                        {activeReport.preview.validated_sql.map((sql, sIdx) => (
                          <CodePanel
                            key={sIdx}
                            title={`Validated SQL #${sIdx + 1}`}
                            language="sql"
                            code={sql}
                          />
                        ))}
                      </>
                    ) : (
                      <p className="text-muted-foreground">No structured preview available.</p>
                    )}
                  </TabsContent>
                </Tabs>
              </CardContent>
            </Card>
          )}

          {/* Report History */}
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-sm">Generated Report History</CardTitle>
              <CardDescription>
                Session-scoped compiled artifacts stored safely under your active session workspace.
              </CardDescription>
            </CardHeader>
            <CardContent>
              {savedReports.length === 0 ? (
                <p className="text-xs text-muted-foreground">
                  No reports compiled in this session yet.
                </p>
              ) : (
                <div className="divide-y divide-border rounded-lg border border-border">
                  {savedReports.map((rep) => (
                    <div
                      key={rep.report_id}
                      className="flex flex-wrap items-center justify-between gap-2 p-3 text-xs"
                    >
                      <div className="min-w-0 flex-1 space-y-0.5">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-semibold text-foreground">{rep.title}</span>
                          <Badge variant="neutral">{rep.format.toUpperCase()}</Badge>
                          <span className="font-mono text-[11px] text-muted-foreground tabular-nums">
                            {formatBytes(rep.size_bytes)}
                          </span>
                        </div>
                        <p className="text-[11px] text-muted-foreground">
                          {rep.safe_filename} • {formatDateTime(rep.created_at)}
                        </p>
                      </div>

                      <div className="flex items-center gap-1.5">
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          onClick={() => void handleLoadReport(rep.report_id)}
                        >
                          Preview
                        </Button>
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          disabled={downloadingId === rep.report_id}
                          onClick={() => void handleDownload(rep)}
                        >
                          <Download className="h-3.5 w-3.5" />
                          Download
                        </Button>
                        <Button
                          type="button"
                          variant="ghost"
                          size="sm"
                          aria-label={`Delete report ${rep.title}`}
                          onClick={() => void handleDelete(rep.report_id)}
                        >
                          <Trash2 className="h-3.5 w-3.5 text-destructive" />
                        </Button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>
        </div>
      )}
    </div>
  );
}
