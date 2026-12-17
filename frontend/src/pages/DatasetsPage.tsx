import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import {
  AlertTriangle,
  Check,
  Database,
  FileSpreadsheet,
  GitBranch,
  Info,
  Loader2,
  RefreshCw,
  ShieldAlert,
  Trash2,
  X,
} from "lucide-react";
import { toast } from "sonner";
import { CodePanel } from "@/components/common/CodePanel";
import { EmptyState } from "@/components/common/EmptyState";
import { ErrorBanner } from "@/components/common/ErrorBanner";
import { ResultTable } from "@/components/chat/ResultTable";
import { RelationshipGraph } from "@/components/relationships/RelationshipGraph";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { CsvDropzone } from "@/components/upload/CsvDropzone";
import { useSession } from "@/hooks/useSession";
import {
  formatApiError,
  formatBytes,
  formatCellValue,
  formatDateTime,
  formatNumber,
  maskIdentifier,
} from "@/lib/format";
import { apiClient } from "@/services/api";
import type {
  ColumnProfileDetail,
  DataQualityFinding,
  RelationshipPreviewResponse,
  RelationshipSchema,
} from "@/types/api";

const PREVIEW_PAGE_SIZE = 50;

function qualityVariant(score: number): "success" | "warning" | "destructive" {
  if (score >= 85) return "success";
  if (score >= 60) return "warning";
  return "destructive";
}

function severityVariant(sev: DataQualityFinding["severity"]): "default" | "warning" | "destructive" {
  if (sev === "critical") return "destructive";
  if (sev === "warning") return "warning";
  return "default";
}

export function DatasetsPage() {
  const queryClient = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();
  const {
    session,
    datasets,
    datasetsLoading,
    datasetsError,
    relationships,
    refreshSessionData,
  } = useSession();

  const sessionId = session?.session_id ?? "";
  const requestedId = searchParams.get("selected");
  const [manualSelectedId, setManualSelectedId] = useState<string>("");
  const [activeTab, setActiveTab] = useState<string>("preview");
  const [previewOffset, setPreviewOffset] = useState<number>(0);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [detectingRels, setDetectingRels] = useState(false);
  const [updatingRelId, setUpdatingRelId] = useState<string | null>(null);
  const [selectedRelId, setSelectedRelId] = useState<string | null>(null);
  const [previewingRelId, setPreviewingRelId] = useState<string | null>(null);
  const [joinPreview, setJoinPreview] = useState<RelationshipPreviewResponse | null>(null);

  const selectedId =
    requestedId && datasets.some((d) => d.dataset_id === requestedId)
      ? requestedId
      : datasets.some((d) => d.dataset_id === manualSelectedId)
        ? manualSelectedId
        : (datasets[0]?.dataset_id ?? "");

  const activeDataset = datasets.find((d) => d.dataset_id === selectedId) ?? null;

  const previewQuery = useQuery({
    queryKey: ["dataset-preview", sessionId, selectedId, previewOffset],
    queryFn: () =>
      apiClient.getDatasetPreview(sessionId, selectedId, PREVIEW_PAGE_SIZE, previewOffset),
    enabled: Boolean(sessionId && selectedId && activeTab === "preview"),
  });

  const schemaQuery = useQuery({
    queryKey: ["dataset-schema", sessionId, selectedId],
    queryFn: () => apiClient.getDatasetSchema(sessionId, selectedId),
    enabled: Boolean(sessionId && selectedId && activeTab === "schema"),
  });

  const profileQuery = useQuery({
    queryKey: ["dataset-profile", sessionId, selectedId],
    queryFn: () => apiClient.getDatasetProfile(sessionId, selectedId),
    enabled: Boolean(sessionId && selectedId && activeTab === "stats"),
  });

  const qualityQuery = useQuery({
    queryKey: ["dataset-quality", sessionId, selectedId],
    queryFn: () => apiClient.getDatasetQuality(sessionId, selectedId),
    enabled: Boolean(sessionId && selectedId && activeTab === "quality"),
  });

  const handleDeleteDataset = async (datasetId: string, filename: string) => {
    if (!sessionId) return;
    setDeletingId(datasetId);
    try {
      await apiClient.deleteDataset(sessionId, datasetId);
      toast.success(`Deleted '${filename}' and cleaned up dependent metadata.`);
      await refreshSessionData();
    } catch (err) {
      toast.error(formatApiError(err));
    } finally {
      setDeletingId(null);
    }
  };

  const handleDetectRelationships = async () => {
    if (!sessionId) return;
    setDetectingRels(true);
    try {
      const res = await apiClient.detectRelationships(sessionId);
      queryClient.setQueryData(["relationships", sessionId], res.relationships);
      toast.success(`Scanned datasets: ${res.relationships.length} relationship candidate(s) found.`);
    } catch (err) {
      toast.error(formatApiError(err));
    } finally {
      setDetectingRels(false);
    }
  };

  const handleToggleConfirmRelationship = async (rel: RelationshipSchema) => {
    if (!sessionId) return;
    setUpdatingRelId(rel.relationship_id);
    try {
      await apiClient.upsertRelationship(sessionId, {
        left_dataset_id: rel.left_dataset_id,
        left_column: rel.left_column,
        right_dataset_id: rel.right_dataset_id,
        right_column: rel.right_column,
        confirmed: !rel.confirmed,
      });
      await refreshSessionData();
      toast.success(
        !rel.confirmed
          ? `Confirmed join ${rel.left_table}.${rel.left_column} = ${rel.right_table}.${rel.right_column}`
          : "Marked join relationship as unconfirmed",
      );
    } catch (err) {
      toast.error(formatApiError(err));
    } finally {
      setUpdatingRelId(null);
    }
  };

  const handleDeleteRelationship = async (relationshipId: string) => {
    if (!sessionId) return;
    setUpdatingRelId(relationshipId);
    try {
      await apiClient.deleteRelationship(sessionId, relationshipId);
      if (joinPreview?.relationship_id === relationshipId) {
        setJoinPreview(null);
      }
      if (selectedRelId === relationshipId) {
        setSelectedRelId(null);
      }
      await refreshSessionData();
      toast.success("Removed relationship.");
    } catch (err) {
      toast.error(formatApiError(err));
    } finally {
      setUpdatingRelId(null);
    }
  };

  const handlePreviewJoin = async (rel: RelationshipSchema) => {
    if (!sessionId) return;
    setSelectedRelId(rel.relationship_id);
    setPreviewingRelId(rel.relationship_id);
    try {
      const preview = await apiClient.previewRelationship(sessionId, rel.relationship_id, 25);
      setJoinPreview(preview);
    } catch (err) {
      toast.error(formatApiError(err));
    } finally {
      setPreviewingRelId(null);
    }
  };

  const renderStatProfileCard = (col: ColumnProfileDetail) => (
    <div key={col.column_name} className="rounded-xl border border-border bg-background p-4">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-2.5">
        <div>
          <p className="text-sm font-semibold text-foreground">{col.original_name}</p>
          <p className="font-mono text-[11px] text-muted-foreground">{col.column_name}</p>
        </div>
        <div className="flex items-center gap-1.5">
          <Badge variant="neutral">{col.logical_type}</Badge>
          <Badge variant="secondary">{col.classification}</Badge>
        </div>
      </div>

      {col.numeric_stats && (
        <div className="mt-3 grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
          <div className="rounded-lg bg-muted/50 p-2">
            <span className="text-muted-foreground">Min / Max</span>
            <p className="mt-0.5 font-semibold tabular-nums">
              {formatNumber(col.numeric_stats.min)} / {formatNumber(col.numeric_stats.max)}
            </p>
          </div>
          <div className="rounded-lg bg-muted/50 p-2">
            <span className="text-muted-foreground">Mean / Median</span>
            <p className="mt-0.5 font-semibold tabular-nums">
              {formatNumber(col.numeric_stats.mean)} / {formatNumber(col.numeric_stats.median)}
            </p>
          </div>
          <div className="rounded-lg bg-muted/50 p-2">
            <span className="text-muted-foreground">Std Dev / Sum</span>
            <p className="mt-0.5 font-semibold tabular-nums">
              {formatNumber(col.numeric_stats.std)} / {formatNumber(col.numeric_stats.sum)}
            </p>
          </div>
          <div className="rounded-lg bg-muted/50 p-2">
            <span className="text-muted-foreground">Q25 / Q75 • Missing</span>
            <p className="mt-0.5 font-semibold tabular-nums">
              {formatNumber(col.numeric_stats.q25)} / {formatNumber(col.numeric_stats.q75)} •{" "}
              {col.numeric_stats.missing_pct.toFixed(1)}%
            </p>
          </div>
        </div>
      )}

      {col.categorical_stats && (
        <div className="mt-3 space-y-2 text-xs">
          <div className="flex flex-wrap gap-4 text-muted-foreground">
            <span>
              Unique values:{" "}
              <strong className="text-foreground tabular-nums">
                {col.categorical_stats.unique_count.toLocaleString()}
              </strong>
            </span>
            <span>
              Missing:{" "}
              <strong className="text-foreground tabular-nums">
                {col.categorical_stats.missing_pct.toFixed(1)}%
              </strong>
            </span>
          </div>
          {col.categorical_stats.top_categories.length > 0 && (
            <div className="space-y-1.5 pt-1">
              {col.categorical_stats.top_categories.slice(0, 6).map((cat) => (
                <div key={cat.value} className="space-y-0.5">
                  <div className="flex items-center justify-between text-[11px]">
                    <span className="truncate font-medium text-foreground">{cat.value}</span>
                    <span className="shrink-0 tabular-nums text-muted-foreground">
                      {cat.count.toLocaleString()} ({cat.pct.toFixed(1)}%)
                    </span>
                  </div>
                  <div className="h-1.5 w-full overflow-hidden rounded-full bg-muted">
                    <div
                      className="h-full rounded-full bg-primary"
                      style={{ width: `${Math.min(100, Math.max(2, cat.pct))}%` }}
                    />
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {col.temporal_stats && (
        <div className="mt-3 grid grid-cols-2 gap-2 text-xs sm:grid-cols-3">
          <div className="rounded-lg bg-muted/50 p-2">
            <span className="text-muted-foreground">Earliest Date</span>
            <p className="mt-0.5 font-semibold tabular-nums">
              {col.temporal_stats.earliest ?? "—"}
            </p>
          </div>
          <div className="rounded-lg bg-muted/50 p-2">
            <span className="text-muted-foreground">Latest Date</span>
            <p className="mt-0.5 font-semibold tabular-nums">
              {col.temporal_stats.latest ?? "—"}
            </p>
          </div>
          <div className="rounded-lg bg-muted/50 p-2">
            <span className="text-muted-foreground">Invalid / Missing</span>
            <p className="mt-0.5 font-semibold tabular-nums">
              {col.temporal_stats.invalid_count} invalid •{" "}
              {col.temporal_stats.missing_pct.toFixed(1)}%
            </p>
          </div>
        </div>
      )}
    </div>
  );

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-semibold tracking-tight">Datasets</h2>
          <p className="text-sm text-muted-foreground">
            Upload multiple CSV datasets, inspect inferred schemas, profiles, quality diagnostics, and join relationships.
          </p>
        </div>
      </div>

      <CsvDropzone
        compact
        onUploadComplete={(res) => {
          if (res.uploaded.length > 0 && window.location.pathname === "/datasets") {
            const firstId = res.uploaded[0].dataset_id;
            setManualSelectedId(firstId);
            setPreviewOffset(0);
            setSearchParams({ selected: firstId });
          }
        }}
      />

      {datasetsError && (
        <ErrorBanner
          title="Unable to load session datasets"
          message={datasetsError}
          onRetry={() => void refreshSessionData()}
        />
      )}

      {datasetsLoading ? (
        <Card>
          <CardContent className="space-y-3 p-6">
            <div className="h-5 w-40 animate-pulse rounded bg-muted" />
            <div className="h-32 animate-pulse rounded-lg bg-muted" />
          </CardContent>
        </Card>
      ) : datasets.length === 0 ? (
        <EmptyState
          icon={FileSpreadsheet}
          title="No datasets uploaded yet"
          description="Upload one or more CSV files above or click 'Try sample data' to explore previews, inferred schemas, and multi-file relationships."
        />
      ) : (
        <div className="grid gap-6 lg:grid-cols-12">
          {/* Dataset Inventory Sidebar */}
          <div className="space-y-2.5 lg:col-span-4">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold">Registered Datasets ({datasets.length})</h3>
            </div>
            <div className="space-y-2">
              {datasets.map((ds) => {
                const selected = ds.dataset_id === selectedId;
                return (
                  <div
                    key={ds.dataset_id}
                    className={`rounded-xl border p-3.5 transition-colors ${
                      selected
                        ? "border-primary bg-primary/10"
                        : "border-border bg-card hover:border-primary/40"
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <button
                        type="button"
                        onClick={() => {
                          setManualSelectedId(ds.dataset_id);
                          setPreviewOffset(0);
                          setSearchParams({ selected: ds.dataset_id });
                        }}
                        className="min-w-0 flex-1 text-left cursor-pointer"
                      >
                        <div className="flex items-center gap-2">
                          <Database className="h-4 w-4 shrink-0 text-teal-600 dark:text-teal-400" />
                          <span className="truncate text-sm font-semibold text-foreground">
                            {ds.original_filename}
                          </span>
                        </div>
                        <p className="mt-1 font-mono text-[11px] text-muted-foreground">
                          {ds.table_name} • {maskIdentifier(ds.dataset_id)}
                        </p>
                      </button>

                      <Button
                        variant="ghost"
                        size="icon"
                        disabled={deletingId === ds.dataset_id}
                        onClick={() => void handleDeleteDataset(ds.dataset_id, ds.original_filename)}
                        aria-label={`Delete dataset ${ds.original_filename}`}
                        className="h-7 w-7 shrink-0"
                      >
                        {deletingId === ds.dataset_id ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <Trash2 className="h-3.5 w-3.5 text-muted-foreground hover:text-destructive" />
                        )}
                      </Button>
                    </div>

                    <div className="mt-3 flex flex-wrap items-center gap-1.5 text-[11px]">
                      <Badge variant="neutral" className="tabular-nums">
                        {ds.row_count.toLocaleString()} rows × {ds.column_count} cols
                      </Badge>
                      <Badge variant={qualityVariant(ds.quality_score)} className="tabular-nums">
                        Quality {ds.quality_score.toFixed(0)}/100
                      </Badge>
                      <Badge variant="neutral">{ds.processing_status}</Badge>
                    </div>

                    <div className="mt-2 flex items-center justify-between text-[11px] text-muted-foreground">
                      <span>{formatBytes(ds.file_size_bytes)}</span>
                      <span>{formatDateTime(ds.created_at)}</span>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          {/* Dataset Detail Explorer */}
          <div className="min-w-0 lg:col-span-8">
            {activeDataset && (
              <Card>
                <CardHeader className="border-b border-border">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <CardTitle className="text-base">{activeDataset.original_filename}</CardTitle>
                      <CardDescription>
                        SQL Table <code className="font-mono text-foreground">{activeDataset.table_name}</code> •{" "}
                        {activeDataset.row_count.toLocaleString()} rows • {activeDataset.column_count} columns
                      </CardDescription>
                    </div>
                    <Badge variant={qualityVariant(activeDataset.quality_score)}>
                      Quality Score {activeDataset.quality_score.toFixed(1)}/100
                    </Badge>
                  </div>
                </CardHeader>

                <CardContent className="pt-4">
                  <Tabs value={activeTab} onValueChange={setActiveTab}>
                    <TabsList>
                      <TabsTrigger value="preview">Preview</TabsTrigger>
                      <TabsTrigger value="schema">Schema</TabsTrigger>
                      <TabsTrigger value="stats">Statistics</TabsTrigger>
                      <TabsTrigger value="quality">Data Quality</TabsTrigger>
                      <TabsTrigger value="relationships">
                        Relationships ({relationships.length})
                      </TabsTrigger>
                    </TabsList>

                    {/* 1. Preview Tab */}
                    <TabsContent value="preview" className="space-y-3">
                      {previewQuery.isLoading ? (
                        <div className="h-56 animate-pulse rounded-lg bg-muted" />
                      ) : previewQuery.error ? (
                        <ErrorBanner
                          title="Failed to load preview"
                          message={formatApiError(previewQuery.error)}
                          onRetry={() => void previewQuery.refetch()}
                        />
                      ) : previewQuery.data ? (
                        <>
                          <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
                            <span>
                              Showing paginated preview slice rows{" "}
                              <strong className="text-foreground tabular-nums">
                                {previewQuery.data.total_rows === 0
                                  ? 0
                                  : previewQuery.data.offset + 1}
                                –
                                {Math.min(
                                  previewQuery.data.offset + previewQuery.data.rows.length,
                                  previewQuery.data.total_rows,
                                )}
                              </strong>{" "}
                              of{" "}
                              <strong className="text-foreground tabular-nums">
                                {previewQuery.data.total_rows.toLocaleString()}
                              </strong>{" "}
                              (not full-dataset client filtering)
                            </span>
                            <div className="flex items-center gap-2">
                              <Button
                                size="sm"
                                variant="outline"
                                disabled={previewOffset === 0}
                                onClick={() =>
                                  setPreviewOffset((o) => Math.max(0, o - PREVIEW_PAGE_SIZE))
                                }
                              >
                                Previous
                              </Button>
                              <Button
                                size="sm"
                                variant="outline"
                                disabled={
                                  previewOffset + PREVIEW_PAGE_SIZE >= previewQuery.data.total_rows
                                }
                                onClick={() => setPreviewOffset((o) => o + PREVIEW_PAGE_SIZE)}
                              >
                                Next
                              </Button>
                            </div>
                          </div>

                          {previewQuery.data.rows.length === 0 ? (
                            <EmptyState
                              icon={FileSpreadsheet}
                              title="No rows in this preview range"
                              description="The dataset returned no rows at the current pagination offset."
                            />
                          ) : (
                            <div className="max-h-[420px] overflow-auto rounded-lg border border-border">
                              <table className="w-full text-left text-xs">
                                <thead className="sticky top-0 bg-muted">
                                  <tr>
                                    {previewQuery.data.columns.map((col) => (
                                      <th
                                        key={col}
                                        className="whitespace-nowrap border-b border-border px-3 py-2 font-semibold text-foreground"
                                      >
                                        {col}
                                      </th>
                                    ))}
                                  </tr>
                                </thead>
                                <tbody className="divide-y divide-border">
                                  {previewQuery.data.rows.map((row, rIdx) => (
                                    <tr key={rIdx} className="hover:bg-muted/40">
                                      {previewQuery.data!.columns.map((col) => {
                                        const val = row[col];
                                        const isNull = val === null || val === undefined;
                                        return (
                                          <td
                                            key={col}
                                            className={`whitespace-nowrap px-3 py-1.5 tabular-nums ${
                                              isNull
                                                ? "italic text-muted-foreground"
                                                : typeof val === "number"
                                                  ? "text-right font-mono"
                                                  : ""
                                            }`}
                                          >
                                            {formatCellValue(val)}
                                          </td>
                                        );
                                      })}
                                    </tr>
                                  ))}
                                </tbody>
                              </table>
                            </div>
                          )}
                        </>
                      ) : null}
                    </TabsContent>

                    {/* 2. Schema Tab */}
                    <TabsContent value="schema" className="space-y-3">
                      {schemaQuery.isLoading ? (
                        <div className="h-48 animate-pulse rounded-lg bg-muted" />
                      ) : schemaQuery.error ? (
                        <ErrorBanner
                          title="Failed to load schema"
                          message={formatApiError(schemaQuery.error)}
                          onRetry={() => void schemaQuery.refetch()}
                        />
                      ) : schemaQuery.data ? (
                        <div className="overflow-x-auto rounded-lg border border-border">
                          <table className="w-full text-left text-xs">
                            <thead className="bg-muted">
                              <tr>
                                <th className="border-b border-border px-3 py-2 font-semibold">Original Name</th>
                                <th className="border-b border-border px-3 py-2 font-semibold">SQL Identifier</th>
                                <th className="border-b border-border px-3 py-2 font-semibold">Type (Logical / Physical)</th>
                                <th className="border-b border-border px-3 py-2 font-semibold">Role</th>
                                <th className="border-b border-border px-3 py-2 font-semibold">Nullable</th>
                                <th className="border-b border-border px-3 py-2 font-semibold">Missing / Unique</th>
                                <th className="border-b border-border px-3 py-2 font-semibold">Inference Notes</th>
                              </tr>
                            </thead>
                            <tbody className="divide-y divide-border">
                              {schemaQuery.data.columns.map((col) => (
                                <tr key={col.column_id} className="hover:bg-muted/30">
                                  <td className="px-3 py-2 font-medium text-foreground">{col.original_name}</td>
                                  <td className="px-3 py-2 font-mono text-muted-foreground">{col.column_name}</td>
                                  <td className="px-3 py-2">
                                    <Badge variant="neutral">{col.logical_type}</Badge>{" "}
                                    <span className="font-mono text-[11px] text-muted-foreground">
                                      ({col.physical_type})
                                    </span>
                                  </td>
                                  <td className="px-3 py-2">
                                    <Badge variant="secondary">{col.classification}</Badge>
                                  </td>
                                  <td className="px-3 py-2">{col.nullable ? "Yes" : "No"}</td>
                                  <td className="px-3 py-2 tabular-nums">
                                    {col.missing_count} ({col.missing_pct.toFixed(1)}%) / {col.unique_count}
                                  </td>
                                  <td className="px-3 py-2">
                                    {col.ambiguous_date_format ? (
                                      <span className="inline-flex items-center gap-1 text-amber-600 dark:text-amber-400">
                                        <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                                        Ambiguous date kept as VARCHAR
                                      </span>
                                    ) : col.date_parsing_confidence !== null &&
                                      col.date_parsing_confidence !== undefined ? (
                                      <span className="text-muted-foreground">
                                        Date confidence: {(col.date_parsing_confidence * 100).toFixed(0)}%
                                      </span>
                                    ) : (
                                      <span className="text-muted-foreground">—</span>
                                    )}
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      ) : null}
                    </TabsContent>

                    {/* 3. Statistics Tab */}
                    <TabsContent value="stats" className="space-y-3">
                      {profileQuery.isLoading ? (
                        <div className="h-56 animate-pulse rounded-lg bg-muted" />
                      ) : profileQuery.error ? (
                        <ErrorBanner
                          title="Failed to load statistics"
                          message={formatApiError(profileQuery.error)}
                          onRetry={() => void profileQuery.refetch()}
                        />
                      ) : profileQuery.data ? (
                        <div className="space-y-3">
                          <div className="flex flex-wrap gap-2 text-xs">
                            <Badge variant="neutral" className="tabular-nums">
                              Missing cells: {profileQuery.data.missing_value_count.toLocaleString()}
                            </Badge>
                            <Badge variant="neutral" className="tabular-nums">
                              Duplicate rows: {profileQuery.data.duplicate_row_count.toLocaleString()}
                            </Badge>
                          </div>
                          <div className="grid gap-3">
                            {profileQuery.data.column_profiles.map(renderStatProfileCard)}
                          </div>
                        </div>
                      ) : null}
                    </TabsContent>

                    {/* 4. Data Quality Tab */}
                    <TabsContent value="quality" className="space-y-4">
                      {qualityQuery.isLoading ? (
                        <div className="h-48 animate-pulse rounded-lg bg-muted" />
                      ) : qualityQuery.error ? (
                        <ErrorBanner
                          title="Failed to load quality report"
                          message={formatApiError(qualityQuery.error)}
                          onRetry={() => void qualityQuery.refetch()}
                        />
                      ) : qualityQuery.data ? (
                        <>
                          <div className="rounded-xl border border-border bg-muted/30 p-3.5 text-xs">
                            <p className="font-semibold text-foreground">
                              Transparent Quality Score Formula ({qualityQuery.data.quality_score.toFixed(1)}/100)
                            </p>
                            <p className="mt-1 font-mono text-[11px] text-muted-foreground">
                              {qualityQuery.data.breakdown.formula}
                            </p>
                          </div>

                          {qualityQuery.data.findings.length === 0 ? (
                            <EmptyState
                              icon={Check}
                              title="No data quality issues detected"
                              description="Deterministic checks found no missing cells, duplicate rows, constant columns, or suspicious format patterns."
                            />
                          ) : (
                            <div className="space-y-2.5">
                              {qualityQuery.data.findings.map((f, idx) => (
                                <div key={`${f.check_id}-${idx}`} className="rounded-xl border border-border p-3.5 text-xs">
                                  <div className="flex flex-wrap items-center justify-between gap-2">
                                    <div className="flex items-center gap-2">
                                      <Badge variant={severityVariant(f.severity)}>
                                        {f.severity}
                                      </Badge>
                                      <span className="font-semibold text-foreground">{f.check_id}</span>
                                      {f.column_name && (
                                        <code className="rounded bg-muted px-1.5 py-0.5 font-mono text-[11px]">
                                          {f.column_name}
                                        </code>
                                      )}
                                    </div>
                                    <span className="tabular-nums text-muted-foreground">
                                      {f.affected_rows.toLocaleString()} row(s) ({f.affected_pct.toFixed(1)}%)
                                    </span>
                                  </div>
                                  <p className="mt-2 text-foreground">{f.explanation}</p>
                                  <p className="mt-1 text-muted-foreground">
                                    <strong>Suggested remediation:</strong> {f.remediation}
                                  </p>
                                </div>
                              ))}
                            </div>
                          )}
                        </>
                      ) : null}
                    </TabsContent>

                    {/* 5. Relationships Tab */}
                    <TabsContent value="relationships" className="space-y-3">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <p className="text-xs text-muted-foreground">
                          Explicitly confirm or remove multi-file join relationships. Risky many-to-many joins are never auto-approved.
                        </p>
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={detectingRels || datasets.length < 2}
                          onClick={() => void handleDetectRelationships()}
                        >
                          {detectingRels ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          ) : (
                            <RefreshCw className="h-3.5 w-3.5" />
                          )}
                          Detect Relationships
                        </Button>
                      </div>

                      <RelationshipGraph
                  datasets={datasets}
                  relationships={relationships}
                  selectedRelId={selectedRelId}
                  onSelectRelationship={(rel) => setSelectedRelId(rel.relationship_id)}
                  onPreviewJoin={(rel) => void handlePreviewJoin(rel)}
                />

                {previewingRelId && (
                  <div className="flex items-center gap-2 rounded-xl border border-border bg-muted/40 p-3 text-xs text-muted-foreground">
                    <Loader2 className="h-4 w-4 animate-spin text-teal-500" />
                    Running bounded read-only join preview and coverage check...
                  </div>
                )}

                {joinPreview && !previewingRelId && (
                  <div className="space-y-3 rounded-xl border border-border bg-background p-4">
                    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-2.5">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono text-xs font-semibold text-foreground">
                          {joinPreview.left_table}.{joinPreview.left_column} = {joinPreview.right_table}.
                          {joinPreview.right_column}
                        </span>
                        <Badge variant={joinPreview.cardinality === "many_to_many" ? "warning" : "neutral"}>
                          {joinPreview.cardinality}
                        </Badge>
                        <Badge variant={joinPreview.confirmed ? "success" : "warning"}>
                          {joinPreview.confirmed ? "Confirmed Join" : "Unconfirmed Candidate"}
                        </Badge>
                      </div>
                      <Button
                        type="button"
                        variant="ghost"
                        size="sm"
                        onClick={() => setJoinPreview(null)}
                        aria-label="Close join preview"
                      >
                        <X className="h-3.5 w-3.5" />
                        Close
                      </Button>
                    </div>

                    {joinPreview.aggregation_inflation_warning && (
                      <div
                        role="alert"
                        className="flex items-start gap-2 rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-amber-800 dark:text-amber-300"
                      >
                        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                        <span>{joinPreview.aggregation_inflation_warning}</span>
                      </div>
                    )}

                    <div className="grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
                      <div className="rounded-lg bg-muted/50 p-2">
                        <span className="text-muted-foreground">Matched Rows</span>
                        <p className="mt-0.5 font-semibold tabular-nums text-foreground">
                          {joinPreview.matched_joined_rows.toLocaleString()}
                        </p>
                      </div>
                      <div className="rounded-lg bg-muted/50 p-2">
                        <span className="text-muted-foreground">Unmatched Keys (L / R)</span>
                        <p className="mt-0.5 font-semibold tabular-nums text-foreground">
                          {joinPreview.unmatched_left_keys.toLocaleString()} /{" "}
                          {joinPreview.unmatched_right_keys.toLocaleString()}
                        </p>
                      </div>
                      <div className="rounded-lg bg-muted/50 p-2">
                        <span className="text-muted-foreground">Duplicate Keys (L / R)</span>
                        <p className="mt-0.5 font-semibold tabular-nums text-foreground">
                          {joinPreview.duplicate_left_keys.toLocaleString()} /{" "}
                          {joinPreview.duplicate_right_keys.toLocaleString()}
                        </p>
                      </div>
                      <div className="rounded-lg bg-muted/50 p-2">
                        <span className="text-muted-foreground">Row Multiplication</span>
                        <p className="mt-0.5 font-semibold tabular-nums text-foreground">
                          {joinPreview.row_multiplication_factor.toFixed(2)}x
                        </p>
                      </div>
                    </div>

                    {joinPreview.rows.length > 0 ? (
                      <ResultTable
                        columns={joinPreview.columns}
                        rows={joinPreview.rows}
                        truncated={joinPreview.truncated}
                        filenamePrefix={`join_preview_${joinPreview.left_table}_${joinPreview.right_table}`}
                      />
                    ) : (
                      <p className="text-xs text-muted-foreground">
                        Join produced 0 matching rows between the selected key columns.
                      </p>
                    )}

                    <CodePanel title="Join Preview SQL" language="sql" code={joinPreview.validated_sql} />
                  </div>
                )}

                {relationships.length === 0 ? (
                        <EmptyState
                          icon={GitBranch}
                          title="No relationships detected"
                          description={
                            datasets.length < 2
                              ? "Upload at least two related CSV files in this session to detect join keys."
                              : "Click Detect Relationships to scan column compatibility and value overlap."
                          }
                        />
                      ) : (
                        <div className="space-y-2.5">
                          {relationships.map((rel) => (
                            <div key={rel.relationship_id} className="rounded-xl border border-border p-3.5 text-xs">
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <div className="flex flex-wrap items-center gap-2">
                                  <span className="font-mono font-semibold text-foreground">
                                    {rel.left_table}.{rel.left_column} ↔ {rel.right_table}.{rel.right_column}
                                  </span>
                                  <Badge variant="secondary">{rel.cardinality}</Badge>
                                  <Badge variant={rel.confirmed ? "success" : "warning"}>
                                    {rel.confirmed ? "Confirmed" : "Unconfirmed"}
                                  </Badge>
                                  <span className="tabular-nums text-muted-foreground">
                                    Confidence {(rel.confidence_score * 100).toFixed(0)}% • Overlap{" "}
                                    {(rel.match_ratio * 100).toFixed(0)}%
                                  </span>
                                </div>

                                <div className="flex items-center gap-1.5">
                                  <Button
                                    size="sm"
                                    variant={rel.confirmed ? "outline" : "default"}
                                    disabled={updatingRelId === rel.relationship_id}
                                    onClick={() => void handleToggleConfirmRelationship(rel)}
                                  >
                                    {rel.confirmed ? "Unconfirm" : "Confirm Join"}
                                  </Button>
                                  <Button
                                    size="icon"
                                    variant="ghost"
                                    disabled={updatingRelId === rel.relationship_id}
                                    onClick={() => void handleDeleteRelationship(rel.relationship_id)}
                                    aria-label="Delete relationship"
                                  >
                                    <Trash2 className="h-3.5 w-3.5 text-muted-foreground" />
                                  </Button>
                                </div>
                              </div>

                              {rel.evidence.length > 0 && (
                                <ul className="mt-2 space-y-0.5 text-[11px] text-muted-foreground">
                                  {rel.evidence.map((ev, i) => (
                                    <li key={i} className="flex items-start gap-1.5">
                                      <Info className="mt-0.5 h-3 w-3 shrink-0 text-teal-600 dark:text-teal-400" />
                                      <span>{ev}</span>
                                    </li>
                                  ))}
                                </ul>
                              )}

                              {rel.join_risks.length > 0 && (
                                <div className="mt-2 rounded-lg border border-amber-500/30 bg-amber-500/10 p-2 text-[11px] text-amber-800 dark:text-amber-300">
                                  {rel.join_risks.map((risk, i) => (
                                    <p key={i} className="flex items-start gap-1.5">
                                      <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                                      <span>{risk}</span>
                                    </p>
                                  ))}
                                </div>
                              )}
                            </div>
                          ))}
                        </div>
                      )}
                    </TabsContent>
                  </Tabs>
                </CardContent>
              </Card>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
