import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import {
  AlertTriangle,
  CheckCircle2,
  Database,
  GitBranch,
  Info,
  Loader2,
  ShieldAlert,
  ShieldCheck,
} from "lucide-react";
import { EmptyState } from "@/components/common/EmptyState";
import { ErrorBanner } from "@/components/common/ErrorBanner";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useSession } from "@/hooks/useSession";
import { formatApiError } from "@/lib/format";
import { apiClient } from "@/services/api";
import type { DataQualityFinding } from "@/types/api";

function severityBadge(sev: DataQualityFinding["severity"]) {
  if (sev === "critical") return "destructive" as const;
  if (sev === "warning") return "warning" as const;
  return "neutral" as const;
}

export function QualityPage() {
  const { session, datasets } = useSession();
  const sessionId = session?.session_id ?? "";
  const [selectedDatasetId, setSelectedDatasetId] = useState<string>("all");

  const qualitySummaryQuery = useQuery({
    queryKey: ["session-quality", sessionId],
    queryFn: () => apiClient.getSessionQuality(sessionId),
    enabled: Boolean(sessionId && datasets.length > 0),
    retry: false,
  });

  const summary = qualitySummaryQuery.data;

  const visibleDatasetReports = (summary?.datasets ?? []).filter(
    (rep) => selectedDatasetId === "all" || rep.dataset_id === selectedDatasetId,
  );

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-xl font-semibold tracking-tight">Data Quality</h2>
          <p className="text-sm text-muted-foreground">
            Deterministic dataset health diagnostics, transparent scoring breakdown, and cross-dataset
            referential integrity checks.
          </p>
        </div>

        {datasets.length > 0 && (
          <select
            aria-label="Filter quality by dataset"
            value={selectedDatasetId}
            onChange={(e) => setSelectedDatasetId(e.target.value)}
            className="h-9 rounded-lg border border-border bg-background px-3 text-xs text-foreground"
          >
            <option value="all">All Session Datasets ({datasets.length})</option>
            {datasets.map((ds) => (
              <option key={ds.dataset_id} value={ds.dataset_id}>
                {ds.original_filename} ({ds.table_name})
              </option>
            ))}
          </select>
        )}
      </div>

      {datasets.length === 0 ? (
        <EmptyState
          icon={ShieldCheck}
          title="No datasets uploaded"
          description="Upload one or more CSV files to view deterministic data quality checks, missing value ratios, and cross-table key integrity diagnostics."
          action={
            <Link
              to="/datasets"
              className="inline-flex h-8 items-center rounded-lg bg-primary px-3 text-xs font-semibold text-primary-foreground"
            >
              Go to Datasets
            </Link>
          }
        />
      ) : qualitySummaryQuery.isLoading ? (
        <div className="flex items-center gap-2 rounded-xl border border-border bg-card p-6 text-xs text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin text-teal-500" />
          Evaluating dataset quality diagnostics and cross-table referential integrity...
        </div>
      ) : qualitySummaryQuery.error ? (
        <ErrorBanner
          title="Unable to load session quality summary"
          message={formatApiError(qualitySummaryQuery.error)}
          onRetry={() => void qualitySummaryQuery.refetch()}
        />
      ) : (
        summary && (
          <div className="space-y-5">
            {/* Session summary strip */}
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              <Card>
                <CardContent className="p-4">
                  <p className="text-[11px] font-medium text-muted-foreground">Session Mean Quality</p>
                  <p className="mt-1 text-2xl font-bold tabular-nums text-foreground">
                    {summary.mean_quality_score !== null
                      ? `${summary.mean_quality_score.toFixed(1)}%`
                      : "—"}
                  </p>
                  <p className="text-[11px] text-muted-foreground">
                    Across {summary.dataset_count} dataset(s)
                  </p>
                </CardContent>
              </Card>
              <Card>
                <CardContent className="p-4">
                  <p className="text-[11px] font-medium text-muted-foreground">Total Records</p>
                  <p className="mt-1 text-2xl font-bold tabular-nums text-foreground">
                    {summary.total_rows.toLocaleString()}
                  </p>
                  <p className="text-[11px] text-muted-foreground">Read-only profiled rows</p>
                </CardContent>
              </Card>
              <Card>
                <CardContent className="p-4">
                  <p className="text-[11px] font-medium text-muted-foreground">Total Findings</p>
                  <p className="mt-1 text-2xl font-bold tabular-nums text-foreground">
                    {summary.total_findings}
                  </p>
                  <div className="mt-1 flex flex-wrap gap-1.5 text-[10px]">
                    <Badge variant="destructive">Critical: {summary.severity_counts.critical ?? 0}</Badge>
                    <Badge variant="warning">Warning: {summary.severity_counts.warning ?? 0}</Badge>
                    <Badge variant="neutral">Info: {summary.severity_counts.info ?? 0}</Badge>
                  </div>
                </CardContent>
              </Card>
              <Card>
                <CardContent className="p-4">
                  <p className="text-[11px] font-medium text-muted-foreground">Cross-Dataset Issues</p>
                  <p className="mt-1 text-2xl font-bold tabular-nums text-foreground">
                    {summary.cross_dataset_findings.length}
                  </p>
                  <p className="text-[11px] text-muted-foreground">Referential &amp; join risks</p>
                </CardContent>
              </Card>
            </div>

            {/* Transparent Formula Card */}
            <Card>
              <CardContent className="flex items-start gap-2.5 p-4 text-xs">
                <Info className="mt-0.5 h-4 w-4 shrink-0 text-teal-500" />
                <div>
                  <p className="font-semibold text-foreground">Deterministic Quality Score Formula</p>
                  <code className="mt-1 block rounded bg-muted px-2 py-1 font-mono text-[11px] text-foreground">
                    {summary.scoring_formula}
                  </code>
                  <p className="mt-1 text-[11px] text-muted-foreground">
                    Uploaded datasets are never silently altered; findings distinguish informational
                    observations from warnings and critical integrity gaps.
                  </p>
                </div>
              </CardContent>
            </Card>

            {/* Cross-dataset Referential & Join Integrity Findings */}
            {summary.cross_dataset_findings.length > 0 && (
              <Card>
                <CardHeader className="pb-2">
                  <CardTitle className="flex items-center gap-2 text-sm">
                    <GitBranch className="h-4 w-4 text-indigo-500" />
                    Cross-Dataset Referential Integrity &amp; Relationship Diagnostics
                  </CardTitle>
                  <CardDescription>
                    Evaluated dynamically against detected and confirmed session relationships.
                  </CardDescription>
                </CardHeader>
                <CardContent className="space-y-2.5">
                  {summary.cross_dataset_findings.map((finding, idx) => (
                    <div
                      key={`${finding.check_id}-${idx}`}
                      className="rounded-lg border border-border bg-background p-3 text-xs"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-2">
                          <Badge variant={severityBadge(finding.severity)}>{finding.severity}</Badge>
                          <span className="font-mono font-semibold text-foreground">
                            {finding.table_name} • {finding.column_name}
                          </span>
                        </div>
                        <span className="font-mono text-[11px] text-muted-foreground tabular-nums">
                          {finding.affected_rows.toLocaleString()} row(s) ({finding.affected_pct}%)
                        </span>
                      </div>
                      <p className="mt-1.5 text-foreground">{finding.explanation}</p>
                      <p className="mt-0.5 text-[11px] text-muted-foreground">
                        Remediation: {finding.remediation}
                      </p>
                    </div>
                  ))}
                </CardContent>
              </Card>
            )}

            {/* Per-Dataset Breakdown */}
            <div className="space-y-4">
              {visibleDatasetReports.map((rep) => {
                const dsMeta = datasets.find((d) => d.dataset_id === rep.dataset_id);
                return (
                <Card key={rep.dataset_id}>
                  <CardHeader className="pb-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <Database className="h-4 w-4 text-teal-500" />
                        <CardTitle className="text-sm">{rep.table_name}</CardTitle>
                        <Badge
                          variant={
                            rep.quality_score >= 85
                              ? "success"
                              : rep.quality_score >= 60
                                ? "warning"
                                : "destructive"
                          }
                        >
                          Score: {rep.quality_score.toFixed(1)}%
                        </Badge>
                      </div>
                      <Link
                        to={`/datasets?selected=${encodeURIComponent(rep.dataset_id)}`}
                        className="text-xs font-medium text-teal-600 hover:underline dark:text-teal-400"
                      >
                        Inspect Dataset
                      </Link>
                    </div>
                    <CardDescription className="text-[11px] tabular-nums">
                      {dsMeta ? `${dsMeta.row_count.toLocaleString()} rows • ${dsMeta.column_count} cols • ` : ""}
                      {rep.missing_cell_count.toLocaleString()} missing cells •{" "}
                      {rep.duplicate_row_count.toLocaleString()} duplicate rows
                    </CardDescription>
                  </CardHeader>
                  <CardContent className="space-y-2.5">
                    {rep.findings.length === 0 ? (
                      <div className="flex items-center gap-2 rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-3 text-xs text-emerald-700 dark:text-emerald-300">
                        <CheckCircle2 className="h-4 w-4 shrink-0" />
                        No structural or formatting quality issues detected in this dataset.
                      </div>
                    ) : (
                      rep.findings.map((finding, fIdx) => (
                        <div
                          key={`${rep.dataset_id}-${finding.check_id}-${fIdx}`}
                          className="rounded-lg border border-border bg-muted/20 p-3 text-xs"
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="flex flex-wrap items-center gap-1.5">
                              {finding.severity === "critical" ? (
                                <ShieldAlert className="h-3.5 w-3.5 text-destructive" />
                              ) : (
                                <AlertTriangle className="h-3.5 w-3.5 text-amber-500" />
                              )}
                              <Badge variant={severityBadge(finding.severity)}>
                                {finding.severity}
                              </Badge>
                              <code className="rounded bg-muted px-1.5 py-0.5 font-mono text-[11px]">
                                {finding.check_id}
                              </code>
                              <span className="font-mono font-medium text-foreground">
                                {finding.column_name ?? "dataset-level"}
                              </span>
                            </div>
                            <span className="font-mono text-[11px] text-muted-foreground tabular-nums">
                              {finding.affected_rows.toLocaleString()} row(s) ({finding.affected_pct}
                              %)
                            </span>
                          </div>
                          <p className="mt-1.5 text-foreground">{finding.explanation}</p>
                          <p className="mt-0.5 text-[11px] text-muted-foreground">
                            Suggestion: {finding.remediation}
                          </p>
                        </div>
                      ))
                    )}
                  </CardContent>
                </Card>
                );
              })}
            </div>
          </div>
        )
      )}
    </div>
  );
}
