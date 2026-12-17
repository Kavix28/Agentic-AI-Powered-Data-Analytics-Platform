import type {
  AnomalyDetectRequest,
  AnomalyDetectResponse,
  ApiErrorEnvelope,
  CacheStatsResponse,
  ChatAnalysisResponse,
  ChatRequest,
  DashboardFilterInput,
  DashboardResponse,
  DataQualityReport,
  DatasetPreviewResponse,
  DatasetProfileResponse,
  DatasetSchemaResponse,
  DatasetSummary,
  DatasetUploadResponse,
  ForecastResponse,
  HealthResponse,
  MessageListResponse,
  ProviderStatusResponse,
  ReadinessResponse,
  RelationshipPreviewResponse,
  RelationshipSchema,
  ReportArtifactSummary,
  ReportGenerateRequest,
  SessionCreateResponse,
  SessionDetailResponse,
  SessionQualitySummaryResponse,
  SqlExecuteResponse,
  SqlValidationResponse,
} from "@/types/api";

export const SESSION_STORAGE_KEY = "datalens-session-id";
export const SESSION_TOKEN_STORAGE_KEY = "datalens-session-token";

export class ApiClientError extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId?: string | null;

  constructor(status: number, code: string, message: string, requestId?: string | null) {
    super(message);
    this.status = status;
    this.code = code;
    this.requestId = requestId;
  }
}

async function requestJson<T>(input: string, init?: RequestInit): Promise<T> {
  const isMultipart = init?.body instanceof FormData;
  const response = await fetch(input, {
    ...init,
    headers: {
      ...(isMultipart ? {} : { "Content-Type": "application/json" }),
      ...(init?.headers ?? {}),
    },
  });

  if (!response.ok) {
    let code = "HTTP_ERROR";
    let message = `Request failed with status ${response.status}`;
    let requestId: string | null = null;
    try {
      const payload = (await response.json()) as Partial<ApiErrorEnvelope>;
      if (payload.error) {
        code = payload.error.code ?? code;
        message = payload.error.message ?? message;
        requestId = payload.error.request_id ?? null;
      }
    } catch {
      // Non-JSON error body
    }
    throw new ApiClientError(response.status, code, message, requestId);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  return (await response.json()) as T;
}

function sessionHeaders(sessionId: string): Record<string, string> {
  const hdrs: Record<string, string> = { "X-Session-ID": sessionId };
  try {
    const token = window.sessionStorage.getItem(SESSION_TOKEN_STORAGE_KEY);
    if (token) {
      hdrs["X-Session-Token"] = token;
    }
  } catch {
    // Non-browser test contexts without sessionStorage
  }
  return hdrs;
}

export const apiClient = {
  getHealth(): Promise<HealthResponse> {
    return requestJson<HealthResponse>("/api/v1/health");
  },
  getReadiness(): Promise<ReadinessResponse> {
    return requestJson<ReadinessResponse>("/api/v1/ready");
  },
  createSession(): Promise<SessionCreateResponse> {
    return requestJson<SessionCreateResponse>("/api/v1/sessions", { method: "POST" });
  },
  getSession(sessionId: string): Promise<SessionDetailResponse> {
    return requestJson<SessionDetailResponse>(`/api/v1/sessions/${encodeURIComponent(sessionId)}`, {
      headers: sessionHeaders(sessionId),
    });
  },
  deleteSession(sessionId: string): Promise<void> {
    return requestJson<void>(`/api/v1/sessions/${encodeURIComponent(sessionId)}`, {
      method: "DELETE",
      headers: sessionHeaders(sessionId),
    });
  },
  uploadDatasets(sessionId: string, files: File[]): Promise<DatasetUploadResponse> {
    const form = new FormData();
    for (const file of files) {
      form.append("files", file);
    }
    return requestJson<DatasetUploadResponse>(
      `/api/v1/sessions/${encodeURIComponent(sessionId)}/datasets`,
      { method: "POST", body: form, headers: sessionHeaders(sessionId) },
    );
  },
  listDatasets(sessionId: string): Promise<{ datasets: DatasetSummary[] }> {
    return requestJson<{ datasets: DatasetSummary[] }>(
      `/api/v1/sessions/${encodeURIComponent(sessionId)}/datasets`,
      { headers: sessionHeaders(sessionId) },
    );
  },
  getDataset(sessionId: string, datasetId: string): Promise<DatasetSummary> {
    return requestJson<DatasetSummary>(
      `/api/v1/sessions/${encodeURIComponent(sessionId)}/datasets/${encodeURIComponent(datasetId)}`,
      { headers: sessionHeaders(sessionId) },
    );
  },
  getDatasetPreview(
    sessionId: string,
    datasetId: string,
    limit = 50,
    offset = 0,
  ): Promise<DatasetPreviewResponse> {
    return requestJson<DatasetPreviewResponse>(
      `/api/v1/sessions/${encodeURIComponent(sessionId)}/datasets/${encodeURIComponent(datasetId)}/preview?limit=${limit}&offset=${offset}`,
      { headers: sessionHeaders(sessionId) },
    );
  },
  getDatasetSchema(sessionId: string, datasetId: string): Promise<DatasetSchemaResponse> {
    return requestJson<DatasetSchemaResponse>(
      `/api/v1/sessions/${encodeURIComponent(sessionId)}/datasets/${encodeURIComponent(datasetId)}/schema`,
      { headers: sessionHeaders(sessionId) },
    );
  },
  getDatasetProfile(sessionId: string, datasetId: string): Promise<DatasetProfileResponse> {
    return requestJson<DatasetProfileResponse>(
      `/api/v1/sessions/${encodeURIComponent(sessionId)}/datasets/${encodeURIComponent(datasetId)}/profile`,
      { headers: sessionHeaders(sessionId) },
    );
  },
  getDatasetQuality(sessionId: string, datasetId: string): Promise<DataQualityReport> {
    return requestJson<DataQualityReport>(
      `/api/v1/sessions/${encodeURIComponent(sessionId)}/datasets/${encodeURIComponent(datasetId)}/quality`,
      { headers: sessionHeaders(sessionId) },
    );
  },
  deleteDataset(sessionId: string, datasetId: string): Promise<void> {
    return requestJson<void>(
      `/api/v1/sessions/${encodeURIComponent(sessionId)}/datasets/${encodeURIComponent(datasetId)}`,
      { method: "DELETE", headers: sessionHeaders(sessionId) },
    );
  },
  listRelationships(sessionId: string): Promise<{ relationships: RelationshipSchema[] }> {
    return requestJson<{ relationships: RelationshipSchema[] }>(
      `/api/v1/sessions/${encodeURIComponent(sessionId)}/relationships`,
      { headers: sessionHeaders(sessionId) },
    );
  },
  detectRelationships(sessionId: string): Promise<{ relationships: RelationshipSchema[] }> {
    return requestJson<{ relationships: RelationshipSchema[] }>(
      `/api/v1/sessions/${encodeURIComponent(sessionId)}/relationships/detect`,
      { method: "POST", headers: sessionHeaders(sessionId) },
    );
  },
  upsertRelationship(
    sessionId: string,
    payload: {
      left_dataset_id: string;
      left_column: string;
      right_dataset_id: string;
      right_column: string;
      confirmed: boolean;
    },
  ): Promise<RelationshipSchema> {
    return requestJson<RelationshipSchema>(
      `/api/v1/sessions/${encodeURIComponent(sessionId)}/relationships`,
      { method: "POST", body: JSON.stringify(payload), headers: sessionHeaders(sessionId) },
    );
  },
  deleteRelationship(sessionId: string, relationshipId: string): Promise<void> {
    return requestJson<void>(
      `/api/v1/sessions/${encodeURIComponent(sessionId)}/relationships/${encodeURIComponent(relationshipId)}`,
      { method: "DELETE", headers: sessionHeaders(sessionId) },
    );
  },
  validateSql(sessionId: string, sql: string): Promise<SqlValidationResponse> {
    return requestJson<SqlValidationResponse>(
      `/api/v1/sessions/${encodeURIComponent(sessionId)}/analysis/sql/validate`,
      { method: "POST", body: JSON.stringify({ sql }), headers: sessionHeaders(sessionId) },
    );
  },
  executeSql(sessionId: string, sql: string): Promise<SqlExecuteResponse> {
    return requestJson<SqlExecuteResponse>(
      `/api/v1/sessions/${encodeURIComponent(sessionId)}/analysis/sql/execute`,
      { method: "POST", body: JSON.stringify({ sql }), headers: sessionHeaders(sessionId) },
    );
  },
  getProviderStatus(): Promise<ProviderStatusResponse> {
    return requestJson<ProviderStatusResponse>("/api/v1/providers/status");
  },
  chat(
    sessionId: string,
    payload: ChatRequest,
    signal?: AbortSignal,
  ): Promise<ChatAnalysisResponse> {
    return requestJson<ChatAnalysisResponse>(
      `/api/v1/sessions/${encodeURIComponent(sessionId)}/chat`,
      {
        method: "POST",
        body: JSON.stringify(payload),
        headers: sessionHeaders(sessionId),
        signal,
      },
    );
  },
  listMessages(sessionId: string, limit = 50, offset = 0): Promise<MessageListResponse> {
    return requestJson<MessageListResponse>(
      `/api/v1/sessions/${encodeURIComponent(sessionId)}/messages?limit=${limit}&offset=${offset}`,
      { headers: sessionHeaders(sessionId) },
    );
  },
  getAnalysis(sessionId: string, analysisId: string): Promise<ChatAnalysisResponse> {
    return requestJson<ChatAnalysisResponse>(
      `/api/v1/sessions/${encodeURIComponent(sessionId)}/analysis/${encodeURIComponent(analysisId)}`,
      { headers: sessionHeaders(sessionId) },
    );
  },
  detectAnomalies(sessionId: string, payload: AnomalyDetectRequest): Promise<AnomalyDetectResponse> {
    return requestJson<AnomalyDetectResponse>(
      `/api/v1/sessions/${encodeURIComponent(sessionId)}/anomalies/detect`,
      { method: "POST", body: JSON.stringify(payload), headers: sessionHeaders(sessionId) },
    );
  },
  previewRelationship(
    sessionId: string,
    relationshipId: string,
    limit = 25,
  ): Promise<RelationshipPreviewResponse> {
    return requestJson<RelationshipPreviewResponse>(
      `/api/v1/sessions/${encodeURIComponent(sessionId)}/relationships/${encodeURIComponent(relationshipId)}/preview`,
      { method: "POST", body: JSON.stringify({ limit }), headers: sessionHeaders(sessionId) },
    );
  },
  getSessionQuality(sessionId: string): Promise<SessionQualitySummaryResponse> {
    return requestJson<SessionQualitySummaryResponse>(
      `/api/v1/sessions/${encodeURIComponent(sessionId)}/quality`,
      { headers: sessionHeaders(sessionId) },
    );
  },
  generateDashboard(
    sessionId: string,
    payload: { dataset_ids?: string[]; title?: string; filters?: DashboardFilterInput } = {},
  ): Promise<DashboardResponse> {
    return requestJson<DashboardResponse>(
      `/api/v1/sessions/${encodeURIComponent(sessionId)}/dashboards/generate`,
      { method: "POST", body: JSON.stringify(payload), headers: sessionHeaders(sessionId) },
    );
  },
  listDashboards(sessionId: string): Promise<{ dashboards: DashboardResponse[] }> {
    return requestJson<{ dashboards: DashboardResponse[] }>(
      `/api/v1/sessions/${encodeURIComponent(sessionId)}/dashboards`,
      { headers: sessionHeaders(sessionId) },
    );
  },
  refreshDashboard(
    sessionId: string,
    dashboardId: string,
    filters?: DashboardFilterInput,
  ): Promise<DashboardResponse> {
    return requestJson<DashboardResponse>(
      `/api/v1/sessions/${encodeURIComponent(sessionId)}/dashboards/${encodeURIComponent(dashboardId)}/refresh`,
      {
        method: "POST",
        body: JSON.stringify({ filters: filters ?? null }),
        headers: sessionHeaders(sessionId),
      },
    );
  },
  deleteDashboard(sessionId: string, dashboardId: string): Promise<void> {
    return requestJson<void>(
      `/api/v1/sessions/${encodeURIComponent(sessionId)}/dashboards/${encodeURIComponent(dashboardId)}`,
      { method: "DELETE", headers: sessionHeaders(sessionId) },
    );
  },
  createReport(sessionId: string, payload: ReportGenerateRequest): Promise<ReportArtifactSummary> {
    return requestJson<ReportArtifactSummary>(
      `/api/v1/sessions/${encodeURIComponent(sessionId)}/reports`,
      { method: "POST", body: JSON.stringify(payload), headers: sessionHeaders(sessionId) },
    );
  },
  listReports(sessionId: string): Promise<{ reports: ReportArtifactSummary[] }> {
    return requestJson<{ reports: ReportArtifactSummary[] }>(
      `/api/v1/sessions/${encodeURIComponent(sessionId)}/reports`,
      { headers: sessionHeaders(sessionId) },
    );
  },
  getReport(sessionId: string, reportId: string): Promise<ReportArtifactSummary> {
    return requestJson<ReportArtifactSummary>(
      `/api/v1/sessions/${encodeURIComponent(sessionId)}/reports/${encodeURIComponent(reportId)}`,
      { headers: sessionHeaders(sessionId) },
    );
  },
  async downloadReportBlob(sessionId: string, reportId: string): Promise<Blob> {
    const resp = await fetch(
      `/api/v1/sessions/${encodeURIComponent(sessionId)}/reports/${encodeURIComponent(reportId)}/download`,
      { headers: sessionHeaders(sessionId) },
    );
    if (!resp.ok) {
      let msg = `Download failed with status ${resp.status}`;
      try {
        const payload = (await resp.json()) as Partial<ApiErrorEnvelope>;
        if (payload.error?.message) msg = payload.error.message;
      } catch {
        // Ignore parse failures
      }
      throw new ApiClientError(resp.status, "REPORT_DOWNLOAD_FAILED", msg);
    }
    return resp.blob();
  },
  deleteReport(sessionId: string, reportId: string): Promise<void> {
    return requestJson<void>(
      `/api/v1/sessions/${encodeURIComponent(sessionId)}/reports/${encodeURIComponent(reportId)}`,
      { method: "DELETE", headers: sessionHeaders(sessionId) },
    );
  },
  getCacheStats(sessionId: string): Promise<CacheStatsResponse> {
    return requestJson<CacheStatsResponse>(
      `/api/v1/sessions/${encodeURIComponent(sessionId)}/analysis/cache/stats`,
      { headers: sessionHeaders(sessionId) },
    );
  },
  invalidateCache(sessionId: string): Promise<{ invalidated_entries: number }> {
    return requestJson<{ invalidated_entries: number }>(
      `/api/v1/sessions/${encodeURIComponent(sessionId)}/analysis/cache`,
      { method: "DELETE", headers: sessionHeaders(sessionId) },
    );
  },
  generateForecast(
    sessionId: string,
    payload: {
      dataset_id: string;
      date_column?: string;
      target_column?: string;
      horizon?: number;
      method?: "auto" | "naive" | "exponential_smoothing";
    },
  ): Promise<ForecastResponse> {
    return requestJson<ForecastResponse>(
      `/api/v1/sessions/${encodeURIComponent(sessionId)}/forecast`,
      { method: "POST", body: JSON.stringify(payload), headers: sessionHeaders(sessionId) },
    );
  },
};
