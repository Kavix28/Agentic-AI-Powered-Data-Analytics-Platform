import { Suspense, lazy, useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import {
  Activity,
  ArrowRight,
  BarChart3,
  CheckCircle2,
  Code2,
  Database,
  Filter,
  GitBranch,
  LayoutDashboard,
  Loader2,
  MessageSquare,
  RefreshCw,
  ShieldAlert,
  Sparkles,
  Trash2,
  TrendingUp,
} from "lucide-react";
import { toast } from "sonner";
import { CodePanel } from "@/components/common/CodePanel";
import { EmptyState } from "@/components/common/EmptyState";
import { ErrorBanner } from "@/components/common/ErrorBanner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useSession } from "@/hooks/useSession";
import { formatApiError, formatDateTime, formatNumber } from "@/lib/format";
import { fetchBundledSampleFiles } from "@/lib/sampleData";
import { apiClient } from "@/services/api";
import type {
  DashboardFilterInput,
  DashboardResponse,
  DashboardWidget,
  ForecastResponse,
  MessageItem,
} from "@/types/api";

const LazyPlotlyChart = lazy(() => import("@/components/charts/PlotlyChart"));

function hasDateColumn(logicalType: string): boolean {
  return logicalType === "date" || logicalType === "datetime";
}

function hasNumericMeasure(classification: string, logicalType: string): boolean {
  return (logicalType === "integer" || logicalType === "float") && classification !== "identifier";
}

export function OverviewPage() {
  const queryClient = useQueryClient();
  const { session, datasets, relationships, providerStatus, refreshSessionData } = useSession();
  const sessionId = session?.session_id ?? "";

  const [manualDatasetIds, setManualDatasetIds] = useState<string[] | null>(null);
  const [generatingDash, setGeneratingDash] = useState(false);
  const [refreshingDash, setRefreshingDash] = useState(false);
  const [dashError, setDashError] = useState<string | null>(null);
  const [loadingSample, setLoadingSample] = useState(false);
  const [openSqlWidgets, setOpenSqlWidgets] = useState<Record<string, boolean>>({});

  // Server-validated dashboard filter controls
  const [manualFilterDateColumn, setManualFilterDateColumn] = useState<string>("");
  const [filterDateFrom, setFilterDateFrom] = useState<string>("");
  const [filterDateTo, setFilterDateTo] = useState<string>("");
  const [manualFilterDimColumn, setManualFilterDimColumn] = useState<string>("");
  const [filterDimValue, setFilterDimValue] = useState<string>("");

  // Optional P2 Deterministic Forecasting controls
  const [manualForecastDatasetId, setManualForecastDatasetId] = useState<string>("");
  const [manualForecastDateCol, setManualForecastDateCol] = useState<string>("");
  const [manualForecastTargetCol, setManualForecastTargetCol] = useState<string>("");
  const [forecastMethod, setForecastMethod] = useState<"auto" | "exponential_smoothing" | "naive">(
    "auto",
  );
  const [forecastHorizon, setForecastHorizon] = useState<number>(6);
  const [forecastLoading, setForecastLoading] = useState(false);
  const [forecastError, setForecastError] = useState<string | null>(null);
  const [forecastResult, setForecastResult] = useState<ForecastResponse | null>(null);

  const selectedDatasetIds = useMemo(() => {
    const validIds = new Set(datasets.map((d) => d.dataset_id));
    if (manualDatasetIds !== null) {
      const kept = manualDatasetIds.filter((id) => validIds.has(id));
      if (kept.length > 0 || manualDatasetIds.length === 0) return kept;
    }
    return datasets.map((d) => d.dataset_id);
  }, [datasets, manualDatasetIds]);

  const forecastDatasetId = useMemo(() => {
    if (datasets.some((d) => d.dataset_id === manualForecastDatasetId)) {
      return manualForecastDatasetId;
    }
    return datasets[0]?.dataset_id ?? "";
  }, [datasets, manualForecastDatasetId]);

  const dashboardsQuery = useQuery({
    queryKey: ["dashboards", sessionId],
    queryFn: async () => {
      if (!sessionId) return [] as DashboardResponse[];
      try {
        const res = await apiClient.listDashboards(sessionId);
        return res.dashboards;
      } catch {
        return [] as DashboardResponse[];
      }
    },
    enabled: Boolean(sessionId && datasets.length > 0),
    retry: false,
  });

  const messagesQuery = useQuery({
    queryKey: ["messages", sessionId],
    queryFn: () => apiClient.listMessages(sessionId, 50, 0),
    enabled: Boolean(sessionId),
    retry: false,
  });

  const activeDashboard = useMemo(() => {
    const list = dashboardsQuery.data ?? [];
    return list[0] ?? null;
  }, [dashboardsQuery.data]);

  const dateFilters = useMemo(
    () => (activeDashboard?.available_filters ?? []).filter((f) => f.filter_kind === "date_range"),
    [activeDashboard],
  );
  const categoryFilters = useMemo(
    () => (activeDashboard?.available_filters ?? []).filter((f) => f.filter_kind === "category"),
    [activeDashboard],
  );

  const activeDateFilter = useMemo(
    () =>
      dateFilters.find((f) => f.column_name === manualFilterDateColumn) ?? dateFilters[0] ?? null,
    [dateFilters, manualFilterDateColumn],
  );
  const filterDateColumn = activeDateFilter?.column_name ?? "";
  const filterDateDatasetId = activeDateFilter?.dataset_id ?? "";

  const activeDimFilter = useMemo(
    () =>
      categoryFilters.find((f) => f.column_name === manualFilterDimColumn) ??
      categoryFilters[0] ??
      null,
    [categoryFilters, manualFilterDimColumn],
  );
  const filterDimColumn = activeDimFilter?.column_name ?? "";
  const filterDimDatasetId = activeDimFilter?.dataset_id ?? "";

  const selectedForecastDataset = useMemo(
    () => datasets.find((d) => d.dataset_id === forecastDatasetId) ?? null,
    [datasets, forecastDatasetId],
  );

  const forecastDateColumns = useMemo(
    () => (selectedForecastDataset?.columns ?? []).filter((c) => hasDateColumn(c.logical_type)),
    [selectedForecastDataset],
  );

  const forecastNumericColumns = useMemo(
    () =>
      (selectedForecastDataset?.columns ?? []).filter((c) =>
        hasNumericMeasure(c.classification, c.logical_type),
      ),
    [selectedForecastDataset],
  );

  const forecastDateCol = useMemo(
    () =>
      forecastDateColumns.some((c) => c.column_name === manualForecastDateCol)
        ? manualForecastDateCol
        : (forecastDateColumns[0]?.column_name ?? ""),
    [forecastDateColumns, manualForecastDateCol],
  );

  const forecastTargetCol = useMemo(
    () =>
      forecastNumericColumns.some((c) => c.column_name === manualForecastTargetCol)
        ? manualForecastTargetCol
        : (forecastNumericColumns[0]?.column_name ?? ""),
    [forecastNumericColumns, manualForecastTargetCol],
  );

  const meanQuality = useMemo(() => {
    if (datasets.length === 0) return null;
    const sum = datasets.reduce((acc, ds) => acc + ds.quality_score, 0);
    return sum / datasets.length;
  }, [datasets]);

  const recentAnalyses = useMemo(() => {
    const items: MessageItem[] = messagesQuery.data?.messages ?? [];
    return items.filter((m) => m.role === "assistant" && m.response).slice(-4).reverse();
  }, [messagesQuery.data]);

  const buildFilterPayload = (): DashboardFilterInput | undefined => {
    const payload: DashboardFilterInput = {};
    if (filterDateColumn && (filterDateFrom || filterDateTo)) {
      payload.dataset_id = filterDateDatasetId || undefined;
      payload.date_column = filterDateColumn;
      payload.date_from = filterDateFrom || undefined;
      payload.date_to = filterDateTo || undefined;
    }
    if (filterDimColumn && filterDimValue) {
      if (!payload.dataset_id) {
        payload.dataset_id = filterDimDatasetId || undefined;
      }
      payload.dimension_column = filterDimColumn;
      payload.dimension_value = filterDimValue;
    }
    return Object.keys(payload).length > 0 ? payload : undefined;
  };

  const handleLoadSample = async () => {
    if (!sessionId) return;
    setLoadingSample(true);
    try {
      const files = await fetchBundledSampleFiles();
      const res = await apiClient.uploadDatasets(sessionId, files);
      toast.success(`Loaded ${res.uploaded.length} sample dataset(s).`);
      await refreshSessionData();
    } catch (err) {
      toast.error(formatApiError(err));
    } finally {
      setLoadingSample(false);
    }
  };

  const handleGenerateDashboard = async () => {
    if (!sessionId || selectedDatasetIds.length === 0) return;
    setGeneratingDash(true);
    setDashError(null);
    try {
      const dash = await apiClient.generateDashboard(sessionId, {
        dataset_ids: selectedDatasetIds,
        filters: buildFilterPayload(),
      });
      queryClient.setQueryData<DashboardResponse[]>(["dashboards", sessionId], (prev) => [
        dash,
        ...(prev ?? []).filter((d) => d.dashboard_id !== dash.dashboard_id),
      ]);
      toast.success(`Generated schema-aware dashboard (${dash.widgets.length} widgets).`);
    } catch (err) {
      const msg = formatApiError(err);
      setDashError(msg);
      toast.error(msg);
    } finally {
      setGeneratingDash(false);
    }
  };

  const handleRefreshDashboard = async (clearFilters = false) => {
    if (!sessionId || !activeDashboard) return;
    setRefreshingDash(true);
    setDashError(null);
    if (clearFilters) {
      setFilterDateFrom("");
      setFilterDateTo("");
      setFilterDimValue("");
    }
    try {
      const updated = await apiClient.refreshDashboard(
        sessionId,
        activeDashboard.dashboard_id,
        clearFilters ? undefined : buildFilterPayload(),
      );
      queryClient.setQueryData<DashboardResponse[]>(["dashboards", sessionId], (prev) => [
        updated,
        ...(prev ?? []).filter((d) => d.dashboard_id !== updated.dashboard_id),
      ]);
      toast.success(clearFilters ? "Cleared filters and refreshed dashboard." : "Dashboard refreshed.");
    } catch (err) {
      const msg = formatApiError(err);
      setDashError(msg);
      toast.error(msg);
    } finally {
      setRefreshingDash(false);
    }
  };

  const handleDeleteDashboard = async () => {
    if (!sessionId || !activeDashboard) return;
    try {
      await apiClient.deleteDashboard(sessionId, activeDashboard.dashboard_id);
      await queryClient.invalidateQueries({ queryKey: ["dashboards", sessionId] });
      toast.success("Removed saved dashboard.");
    } catch (err) {
      toast.error(formatApiError(err));
    }
  };

  const handleRunForecast = async () => {
    if (!sessionId || !forecastDatasetId || !forecastDateCol || !forecastTargetCol) return;
    setForecastLoading(true);
    setForecastError(null);
    try {
      const res = await apiClient.generateForecast(sessionId, {
        dataset_id: forecastDatasetId,
        date_column: forecastDateCol,
        target_column: forecastTargetCol,
        horizon: forecastHorizon,
        method: forecastMethod,
      });
      setForecastResult(res);
    } catch (err) {
      const msg = formatApiError(err);
      setForecastError(msg);
      setForecastResult(null);
      toast.error(msg);
    } finally {
      setForecastLoading(false);
    }
  };

  const toggleWidgetSql = (widgetId: string) => {
    setOpenSqlWidgets((prev) => ({ ...prev, [widgetId]: !prev[widgetId] }));
  };

  const toggleDatasetSelection = (datasetId: string) => {
    const next = selectedDatasetIds.includes(datasetId)
      ? selectedDatasetIds.filter((id) => id !== datasetId)
      : [...selectedDatasetIds, datasetId];
    setManualDatasetIds(next);
  };

  const kpiWidgets: DashboardWidget[] = (activeDashboard?.widgets ?? []).filter(
    (w) => w.widget_type === "kpi",
  );
  const chartWidgets: DashboardWidget[] = (activeDashboard?.widgets ?? []).filter(
    (w) => w.widget_type === "chart" && w.chart,
  );
  const qualityWidgets: DashboardWidget[] = (activeDashboard?.widgets ?? []).filter(
    (w) => w.widget_type === "quality",
  );

  const selectedCategoryFilter = categoryFilters.find((f) => f.column_name === filterDimColumn);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-xl font-semibold tracking-tight text-foreground">
            Workspace Overview
          </h2>
          <p className="text-xs text-muted-foreground">
            Automatic schema-aware dashboards, dataset telemetry, and verified analytical history.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {datasets.length === 0 ? (
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={loadingSample}
              onClick={() => void handleLoadSample()}
            >
              {loadingSample ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Sparkles className="h-3.5 w-3.5" />
              )}
              Try Sample Data
            </Button>
          ) : (
            <Button
              type="button"
              size="sm"
              disabled={generatingDash || selectedDatasetIds.length === 0}
              onClick={() => void handleGenerateDashboard()}
            >
              {generatingDash ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <LayoutDashboard className="h-3.5 w-3.5" />
              )}
              {activeDashboard ? "Regenerate Dashboard" : "Generate Dashboard"}
            </Button>
          )}
          <Link
            to="/analyst"
            className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-border bg-card px-3 text-xs font-medium text-foreground hover:bg-muted"
          >
            Open AI Analyst
            <ArrowRight className="h-3.5 w-3.5" />
          </Link>
        </div>
      </div>

      {/* Session KPI summary strip */}
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Card>
          <CardContent className="flex items-center justify-between p-4">
            <div>
              <p className="text-[11px] font-medium text-muted-foreground">Active Datasets</p>
              <p className="mt-1 text-2xl font-bold tabular-nums text-foreground">
                {datasets.length}
              </p>
            </div>
            <Database className="h-5 w-5 text-teal-500" />
          </CardContent>
        </Card>
        <Card>
          <CardContent className="flex items-center justify-between p-4">
            <div>
              <p className="text-[11px] font-medium text-muted-foreground">Join Relationships</p>
              <p className="mt-1 text-2xl font-bold tabular-nums text-foreground">
                {relationships.length}
              </p>
            </div>
            <GitBranch className="h-5 w-5 text-indigo-500" />
          </CardContent>
        </Card>
        <Card>
          <CardContent className="flex items-center justify-between p-4">
            <div>
              <p className="text-[11px] font-medium text-muted-foreground">Mean Quality Score</p>
              <p className="mt-1 text-2xl font-bold tabular-nums text-foreground">
                {meanQuality !== null ? `${meanQuality.toFixed(1)}%` : "—"}
              </p>
            </div>
            <Activity className="h-5 w-5 text-emerald-500" />
          </CardContent>
        </Card>
        <Card>
          <CardContent className="flex items-center justify-between p-4">
            <div>
              <p className="text-[11px] font-medium text-muted-foreground">Configured AI Engine</p>
              <p className="mt-1 truncate text-sm font-semibold text-foreground">
                {providerStatus
                  ? `${providerStatus.provider.toUpperCase()} • ${providerStatus.available ? "Ready" : "Offline"}`
                  : "Checking..."}
              </p>
            </div>
            <BarChart3 className="h-5 w-5 text-teal-500" />
          </CardContent>
        </Card>
      </div>

      {datasets.length === 0 ? (
        <EmptyState
          icon={LayoutDashboard}
          title="No datasets uploaded yet"
          description="Upload CSV datasets or load our deterministic sample dataset collection to automatically generate KPIs, visualizations, and quality insights."
          action={
            <>
              <Button
                type="button"
                size="sm"
                disabled={loadingSample}
                onClick={() => void handleLoadSample()}
              >
                {loadingSample ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Sparkles className="h-3.5 w-3.5" />
                )}
                Try Sample Data
              </Button>
              <Link
                to="/datasets"
                className="inline-flex h-8 items-center rounded-lg border border-border bg-card px-3 text-xs font-medium text-foreground hover:bg-muted"
              >
                Upload CSVs
              </Link>
            </>
          }
        />
      ) : (
        <div className="space-y-5">
          {/* Dataset selection & dashboard controls */}
          <Card>
            <CardHeader className="pb-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <CardTitle className="text-sm">Automatic Dashboard Workbench</CardTitle>
                  <CardDescription>
                    Select one or more session datasets to compute deterministic KPIs, trend charts,
                    and distributions.
                  </CardDescription>
                </div>
                {activeDashboard && (
                  <div className="flex flex-wrap items-center gap-1.5">
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      disabled={refreshingDash}
                      onClick={() => void handleRefreshDashboard(false)}
                    >
                      {refreshingDash ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <RefreshCw className="h-3.5 w-3.5" />
                      )}
                      Refresh
                    </Button>
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      aria-label="Delete saved dashboard"
                      onClick={() => void handleDeleteDashboard()}
                    >
                      <Trash2 className="h-3.5 w-3.5 text-destructive" />
                    </Button>
                  </div>
                )}
              </div>
            </CardHeader>
            <CardContent className="space-y-3">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-xs font-medium text-muted-foreground">Datasets:</span>
                {datasets.map((ds) => {
                  const active = selectedDatasetIds.includes(ds.dataset_id);
                  return (
                    <button
                      key={ds.dataset_id}
                      type="button"
                      onClick={() => toggleDatasetSelection(ds.dataset_id)}
                      className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs transition ${
                        active
                          ? "border-teal-500 bg-teal-500/15 font-medium text-teal-700 dark:text-teal-300"
                          : "border-border bg-background text-muted-foreground hover:bg-muted"
                      }`}
                    >
                      {active && <CheckCircle2 className="h-3 w-3" />}
                      <span className="font-mono">{ds.table_name}</span>
                      <span className="opacity-70">({ds.row_count.toLocaleString()})</span>
                    </button>
                  );
                })}
              </div>

              {activeDashboard && activeDashboard.available_filters.length > 0 && (
                <div className="flex flex-wrap items-end gap-2.5 rounded-xl border border-border bg-muted/30 p-3 text-xs">
                  <div className="flex items-center gap-1.5 font-medium text-foreground">
                    <Filter className="h-3.5 w-3.5 text-teal-500" />
                    <span>Dashboard Filters</span>
                  </div>

                  {dateFilters.length > 0 && (
                    <>
                      <label className="space-y-1">
                        <span className="block text-[11px] text-muted-foreground">Date Column</span>
                        <select
                          value={filterDateColumn}
                          onChange={(e) => {
                            setManualFilterDateColumn(e.target.value);
                          }}
                          className="h-8 rounded-lg border border-border bg-background px-2 text-xs text-foreground"
                        >
                          {dateFilters.map((df) => (
                            <option key={`${df.dataset_id}-${df.column_name}`} value={df.column_name}>
                              {df.table_name}.{df.column_name}
                            </option>
                          ))}
                        </select>
                      </label>
                      <label className="space-y-1">
                        <span className="block text-[11px] text-muted-foreground">From</span>
                        <input
                          type="date"
                          value={filterDateFrom}
                          onChange={(e) => setFilterDateFrom(e.target.value)}
                          className="h-8 rounded-lg border border-border bg-background px-2 text-xs text-foreground"
                        />
                      </label>
                      <label className="space-y-1">
                        <span className="block text-[11px] text-muted-foreground">To</span>
                        <input
                          type="date"
                          value={filterDateTo}
                          onChange={(e) => setFilterDateTo(e.target.value)}
                          className="h-8 rounded-lg border border-border bg-background px-2 text-xs text-foreground"
                        />
                      </label>
                    </>
                  )}

                  {categoryFilters.length > 0 && (
                    <>
                      <label className="space-y-1">
                        <span className="block text-[11px] text-muted-foreground">Dimension</span>
                        <select
                          value={filterDimColumn}
                          onChange={(e) => {
                            setManualFilterDimColumn(e.target.value);
                            setFilterDimValue("");
                          }}
                          className="h-8 rounded-lg border border-border bg-background px-2 text-xs text-foreground"
                        >
                          {categoryFilters.map((cf) => (
                            <option key={`${cf.dataset_id}-${cf.column_name}`} value={cf.column_name}>
                              {cf.table_name}.{cf.column_name}
                            </option>
                          ))}
                        </select>
                      </label>
                      <label className="space-y-1">
                        <span className="block text-[11px] text-muted-foreground">Value</span>
                        <select
                          value={filterDimValue}
                          onChange={(e) => setFilterDimValue(e.target.value)}
                          className="h-8 rounded-lg border border-border bg-background px-2 text-xs text-foreground"
                        >
                          <option value="">All values</option>
                          {(selectedCategoryFilter?.sample_values ?? []).map((val) => (
                            <option key={val} value={val}>
                              {val}
                            </option>
                          ))}
                        </select>
                      </label>
                    </>
                  )}

                  <Button
                    type="button"
                    size="sm"
                    disabled={refreshingDash}
                    onClick={() => void handleRefreshDashboard(false)}
                  >
                    Apply Filters
                  </Button>
                  {activeDashboard.applied_filters.length > 0 && (
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      disabled={refreshingDash}
                      onClick={() => void handleRefreshDashboard(true)}
                    >
                      Clear Filters
                    </Button>
                  )}
                </div>
              )}

              {dashError && <ErrorBanner title="Dashboard Error" message={dashError} />}

              {activeDashboard && (
                <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-muted-foreground">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span>Generated: {formatDateTime(activeDashboard.generated_at)}</span>
                    <span>•</span>
                    <span className="tabular-nums">{activeDashboard.query_count} queries</span>
                    <span>•</span>
                    <span className="tabular-nums">{activeDashboard.cache_hits} cache hit(s)</span>
                    {activeDashboard.applied_filters.map((af) => (
                      <Badge key={af} variant="secondary">
                        Filter: {af}
                      </Badge>
                    ))}
                  </div>
                  {activeDashboard.invalidated && (
                    <Badge variant="warning">
                      Stale: session datasets or relationships changed — click Refresh
                    </Badge>
                  )}
                </div>
              )}
            </CardContent>
          </Card>

          {activeDashboard ? (
            <>
              {kpiWidgets.length > 0 && (
                <div
                  className={`grid gap-3 sm:grid-cols-2 ${
                    kpiWidgets.length >= 5 ? "lg:grid-cols-5" : "lg:grid-cols-4"
                  }`}
                >
                  {kpiWidgets.map((kpi) => (
                    <Card key={kpi.widget_id}>
                      <CardContent className="space-y-1.5 p-4">
                        <p className="text-[11px] font-medium text-muted-foreground">{kpi.title}</p>
                        <p className="text-xl font-bold tabular-nums text-foreground">
                          {kpi.formatted_value ??
                            (typeof kpi.value === "number"
                              ? formatNumber(kpi.value)
                              : String(kpi.value ?? "—"))}
                        </p>
                        {kpi.subtitle && (
                          <p className="text-[11px] text-muted-foreground">{kpi.subtitle}</p>
                        )}
                        <p className="truncate font-mono text-[10px] text-teal-600 dark:text-teal-400">
                          {kpi.metric_definition}
                        </p>
                        {kpi.validated_sql && (
                          <button
                            type="button"
                            onClick={() => toggleWidgetSql(kpi.widget_id)}
                            className="inline-flex items-center gap-1 text-[11px] font-medium text-muted-foreground hover:text-foreground"
                          >
                            <Code2 className="h-3 w-3" />
                            {openSqlWidgets[kpi.widget_id] ? "Hide SQL" : "Inspect SQL"}
                          </button>
                        )}
                        {openSqlWidgets[kpi.widget_id] && kpi.validated_sql && (
                          <CodePanel
                            title="Widget SQL"
                            language="sql"
                            code={kpi.validated_sql}
                            defaultOpen
                          />
                        )}
                      </CardContent>
                    </Card>
                  ))}
                </div>
              )}

              {(activeDashboard.insights.length > 0 || activeDashboard.warnings.length > 0) && (
                <Card>
                  <CardHeader className="pb-2">
                    <CardTitle className="text-sm">Calculated Dashboard Insights</CardTitle>
                  </CardHeader>
                  <CardContent className="space-y-2 text-xs">
                    {activeDashboard.insights.map((ins, idx) => (
                      <div
                        key={idx}
                        className="flex items-start gap-2 rounded-lg border border-border bg-muted/30 px-3 py-2"
                      >
                        <Sparkles className="mt-0.5 h-3.5 w-3.5 shrink-0 text-teal-500" />
                        <span className="text-foreground">{ins}</span>
                      </div>
                    ))}
                    {activeDashboard.warnings.map((w, idx) => (
                      <div
                        key={`w-${idx}`}
                        className="flex items-start gap-2 rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-amber-800 dark:text-amber-300"
                      >
                        <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                        <span>{w}</span>
                      </div>
                    ))}
                  </CardContent>
                </Card>
              )}

              {chartWidgets.length > 0 && (
                <div className="grid gap-4 lg:grid-cols-2">
                  {chartWidgets.map((widget) => (
                    <div key={widget.widget_id} className="space-y-2">
                      <Suspense
                        fallback={
                          <div className="h-80 animate-pulse rounded-xl border border-border bg-muted/50" />
                        }
                      >
                        <LazyPlotlyChart spec={widget.chart!} />
                      </Suspense>
                      <div className="flex flex-wrap items-center justify-between gap-2 px-1 text-[11px] text-muted-foreground">
                        <span>{widget.methodology}</span>
                        {widget.validated_sql && (
                          <Button
                            type="button"
                            variant="ghost"
                            size="sm"
                            className="h-6 px-2 text-[11px]"
                            onClick={() => toggleWidgetSql(widget.widget_id)}
                          >
                            <Code2 className="h-3 w-3" />
                            {openSqlWidgets[widget.widget_id] ? "Hide SQL" : "Inspect SQL"}
                          </Button>
                        )}
                      </div>
                      {openSqlWidgets[widget.widget_id] && widget.validated_sql && (
                        <CodePanel
                          title={`SQL • ${widget.title}`}
                          language="sql"
                          code={widget.validated_sql}
                          defaultOpen
                        />
                      )}
                    </div>
                  ))}
                </div>
              )}

              {qualityWidgets.length > 0 && (
                <Card>
                  <CardHeader className="pb-2">
                    <CardTitle className="text-sm">Dashboard Data Quality Snapshot</CardTitle>
                  </CardHeader>
                  <CardContent className="grid gap-3 sm:grid-cols-2">
                    {qualityWidgets.map((qw) => (
                      <div
                        key={qw.widget_id}
                        className="rounded-lg border border-border bg-muted/20 p-3 text-xs"
                      >
                        <p className="font-semibold text-foreground">{qw.title}</p>
                        <p className="mt-1 text-lg font-bold tabular-nums text-foreground">
                          {qw.formatted_value ?? String(qw.value ?? "—")}
                        </p>
                        <p className="mt-0.5 text-muted-foreground">{qw.methodology}</p>
                      </div>
                    ))}
                  </CardContent>
                </Card>
              )}
            </>
          ) : (
            <EmptyState
              icon={BarChart3}
              title="Ready to generate your automatic dashboard"
              description="Click 'Generate Dashboard' above to compute schema-aware KPIs, category breakdowns, distributions, and temporal trends directly from DuckDB."
              action={
                <Button
                  type="button"
                  size="sm"
                  disabled={generatingDash || selectedDatasetIds.length === 0}
                  onClick={() => void handleGenerateDashboard()}
                >
                  {generatingDash ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <LayoutDashboard className="h-3.5 w-3.5" />
                  )}
                  Generate Dashboard
                </Button>
              }
            />
          )}

          {/* Deterministic Statistical Time-Series Forecasting */}
          <Card>
            <CardHeader>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <CardTitle className="flex items-center gap-2 text-sm">
                    <TrendingUp className="h-4 w-4 text-teal-500" />
                    Deterministic Time-Series Forecasting
                  </CardTitle>
                  <CardDescription>
                    Classical statistical projection (Holt Linear Exponential Smoothing &amp; Naive
                    baseline) with temporal holdout evaluation and 95% residual intervals.
                  </CardDescription>
                </div>
                <Badge variant="neutral">Statistical baseline • Non-LLM</Badge>
              </div>
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="flex flex-wrap items-end gap-2.5 text-xs">
                <label className="space-y-1">
                  <span className="block text-[11px] text-muted-foreground">Dataset</span>
                  <select
                    aria-label="Forecast dataset"
                    value={forecastDatasetId}
                    onChange={(e) => {
                      setManualForecastDatasetId(e.target.value);
                      setForecastResult(null);
                      setForecastError(null);
                    }}
                    className="h-8 rounded-lg border border-border bg-background px-2 text-xs text-foreground"
                  >
                    {datasets.map((d) => (
                      <option key={d.dataset_id} value={d.dataset_id}>
                        {d.table_name} ({d.row_count} rows)
                      </option>
                    ))}
                  </select>
                </label>

                <label className="space-y-1">
                  <span className="block text-[11px] text-muted-foreground">Date Column</span>
                  <select
                    aria-label="Forecast date column"
                    value={forecastDateCol}
                    onChange={(e) => setManualForecastDateCol(e.target.value)}
                    disabled={forecastDateColumns.length === 0}
                    className="h-8 rounded-lg border border-border bg-background px-2 text-xs text-foreground"
                  >
                    {forecastDateColumns.length === 0 ? (
                      <option value="">No date columns detected</option>
                    ) : (
                      forecastDateColumns.map((c) => (
                        <option key={c.column_name} value={c.column_name}>
                          {c.original_name}
                        </option>
                      ))
                    )}
                  </select>
                </label>

                <label className="space-y-1">
                  <span className="block text-[11px] text-muted-foreground">Target Metric</span>
                  <select
                    aria-label="Forecast target metric"
                    value={forecastTargetCol}
                    onChange={(e) => setManualForecastTargetCol(e.target.value)}
                    disabled={forecastNumericColumns.length === 0}
                    className="h-8 rounded-lg border border-border bg-background px-2 text-xs text-foreground"
                  >
                    {forecastNumericColumns.length === 0 ? (
                      <option value="">No numeric measures detected</option>
                    ) : (
                      forecastNumericColumns.map((c) => (
                        <option key={c.column_name} value={c.column_name}>
                          {c.original_name}
                        </option>
                      ))
                    )}
                  </select>
                </label>

                <label className="space-y-1">
                  <span className="block text-[11px] text-muted-foreground">Method</span>
                  <select
                    aria-label="Forecast method"
                    value={forecastMethod}
                    onChange={(e) =>
                      setForecastMethod(
                        e.target.value as "auto" | "exponential_smoothing" | "naive",
                      )
                    }
                    className="h-8 rounded-lg border border-border bg-background px-2 text-xs text-foreground"
                  >
                    <option value="auto">Auto (Best Holdout RMSE)</option>
                    <option value="exponential_smoothing">Exponential Smoothing (Holt)</option>
                    <option value="naive">Naive Last-Value Baseline</option>
                  </select>
                </label>

                <label className="space-y-1">
                  <span className="block text-[11px] text-muted-foreground">Horizon</span>
                  <select
                    aria-label="Forecast horizon"
                    value={forecastHorizon}
                    onChange={(e) => setForecastHorizon(Number(e.target.value))}
                    className="h-8 rounded-lg border border-border bg-background px-2 text-xs text-foreground"
                  >
                    <option value={3}>3 periods</option>
                    <option value={6}>6 periods</option>
                    <option value={12}>12 periods</option>
                  </select>
                </label>

                <Button
                  type="button"
                  size="sm"
                  disabled={
                    forecastLoading || !forecastDateCol || !forecastTargetCol || !forecastDatasetId
                  }
                  onClick={() => void handleRunForecast()}
                >
                  {forecastLoading ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <TrendingUp className="h-3.5 w-3.5" />
                  )}
                  Run Forecast
                </Button>
              </div>

              {(forecastDateColumns.length === 0 || forecastNumericColumns.length === 0) && (
                <p className="rounded-lg border border-border bg-muted/30 p-3 text-xs text-muted-foreground">
                  This dataset does not contain both a date/datetime column and a numeric measure
                  column required for time-series forecasting.
                </p>
              )}

              {forecastError && <ErrorBanner title="Forecast Unavailable" message={forecastError} />}

              {forecastResult && (
                <div className="space-y-3">
                  <div className="flex flex-wrap gap-2 text-xs">
                    <Badge variant="neutral">
                      Model: {forecastResult.method_selected.replace(/_/g, " ")}
                    </Badge>
                    <Badge variant="neutral">Frequency: {forecastResult.frequency_label}</Badge>
                    <Badge variant="neutral" className="tabular-nums">
                      Observed Periods: {forecastResult.observed_periods}
                    </Badge>
                    {forecastResult.holdout_mae !== null && (
                      <Badge variant="secondary" className="tabular-nums">
                        Holdout MAE: {formatNumber(forecastResult.holdout_mae)}
                      </Badge>
                    )}
                    {forecastResult.holdout_rmse !== null && (
                      <Badge variant="secondary" className="tabular-nums">
                        Holdout RMSE: {formatNumber(forecastResult.holdout_rmse)}
                      </Badge>
                    )}
                    {forecastResult.naive_baseline_rmse !== null && (
                      <Badge variant="neutral" className="tabular-nums">
                        Naive Baseline RMSE: {formatNumber(forecastResult.naive_baseline_rmse)}
                      </Badge>
                    )}
                  </div>

                  <Suspense
                    fallback={
                      <div className="h-80 animate-pulse rounded-xl border border-border bg-muted/50" />
                    }
                  >
                    <LazyPlotlyChart spec={forecastResult.chart} />
                  </Suspense>

                  <div className="space-y-1.5 rounded-lg border border-border bg-muted/20 p-3 text-xs">
                    <p className="font-medium text-foreground">{forecastResult.methodology}</p>
                    {forecastResult.warnings.map((w, idx) => (
                      <p key={`fw-${idx}`} className="text-amber-600 dark:text-amber-400">
                        Warning: {w}
                      </p>
                    ))}
                    {forecastResult.limitations.map((lim, idx) => (
                      <p key={`fl-${idx}`} className="text-muted-foreground">
                        • {lim}
                      </p>
                    ))}
                  </div>
                </div>
              )}
            </CardContent>
          </Card>
        </div>
      )}

      {/* Preserved Recent Analytical Activity */}
      <Card>
        <CardHeader>
          <CardTitle>Recent Analytical Activity</CardTitle>
          <CardDescription>
            Latest verified analyses stored in your active session conversation.
          </CardDescription>
        </CardHeader>
        <CardContent>
          {recentAnalyses.length === 0 ? (
            <EmptyState
              icon={MessageSquare}
              title="No analyses executed yet"
              description="Upload CSV datasets or load sample data and ask your first question in the AI Analyst workspace."
              action={
                <Link
                  to="/analyst"
                  className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-primary px-3 text-xs font-semibold text-primary-foreground"
                >
                  Go to AI Analyst
                  <ArrowRight className="h-3.5 w-3.5" />
                </Link>
              }
            />
          ) : (
            <div className="divide-y divide-border rounded-lg border border-border">
              {recentAnalyses.map((msg) => {
                const res = msg.response!;
                return (
                  <div
                    key={msg.message_id}
                    className="flex flex-wrap items-center justify-between gap-2 p-3 text-xs"
                  >
                    <div className="min-w-0 flex-1 space-y-0.5">
                      <div className="flex flex-wrap items-center gap-2">
                        <Badge variant="neutral">{res.intent.replace(/_/g, " ")}</Badge>
                        {res.invalidated && <Badge variant="warning">Stale</Badge>}
                        <span className="text-muted-foreground">{formatDateTime(msg.created_at)}</span>
                      </div>
                      <p className="truncate font-medium text-foreground">{res.answer}</p>
                    </div>
                    <span className="shrink-0 font-mono text-[11px] text-muted-foreground tabular-nums">
                      {res.execution_meta.total_duration_ms} ms
                    </span>
                  </div>
                );
              })}
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
