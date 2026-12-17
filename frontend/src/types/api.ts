export interface ApiErrorDetail {
  code: string;
  message: string;
  details: Record<string, unknown>;
  request_id?: string | null;
}

export interface ApiErrorEnvelope {
  error: ApiErrorDetail;
}

export interface HealthResponse {
  status: string;
  app_name: string;
  environment: string;
  version: string;
  llm_provider: string;
  llm_model: string | null;
  llm_configured: boolean;
  llm_status_reason: string | null;
  sqlite_ok: boolean;
  schema_version: number;
  max_upload_size_mb?: number;
  max_files_per_session?: number;
}

export interface ReadinessResponse {
  status: string;
  sqlite_ok: boolean;
  schema_version: number;
  upload_dir_writable: boolean;
}

export interface SessionCreateResponse {
  session_id: string;
  access_token?: string | null;
  created_at: string;
  expires_at: string;
  dataset_count: number;
  message_count: number;
}

export interface SessionDetailResponse {
  session_id: string;
  created_at: string;
  updated_at: string;
  expires_at: string;
  last_active_dataset_id: string | null;
  dataset_count: number;
  message_count: number;
}

export type LogicalType =
  | "integer"
  | "float"
  | "boolean"
  | "string"
  | "date"
  | "datetime"
  | "mixed"
  | "unknown";

export type ColumnClassification =
  | "numeric"
  | "categorical"
  | "temporal"
  | "boolean"
  | "identifier"
  | "unknown";

export interface ColumnSchema {
  column_id: string;
  ordinal_position: number;
  original_name: string;
  column_name: string;
  logical_type: LogicalType;
  physical_type: string;
  classification: ColumnClassification;
  nullable: boolean;
  missing_count: number;
  missing_pct: number;
  unique_count: number;
  sample_values: unknown[];
  date_parsing_confidence?: number | null;
  ambiguous_date_format: boolean;
}

export interface NumericColumnStats {
  count: number;
  min: number | null;
  max: number | null;
  mean: number | null;
  median: number | null;
  std: number | null;
  sum: number | null;
  q25: number | null;
  q50: number | null;
  q75: number | null;
  missing_pct: number;
}

export interface CategoryFrequency {
  value: string;
  count: number;
  pct: number;
}

export interface CategoricalColumnStats {
  unique_count: number;
  cardinality_ratio: number;
  top_categories: CategoryFrequency[];
  missing_pct: number;
}

export interface TemporalColumnStats {
  earliest: string | null;
  latest: string | null;
  invalid_count: number;
  missing_pct: number;
}

export interface ColumnProfileDetail {
  column_name: string;
  original_name: string;
  logical_type: LogicalType;
  classification: ColumnClassification;
  numeric_stats: NumericColumnStats | null;
  categorical_stats: CategoricalColumnStats | null;
  temporal_stats: TemporalColumnStats | null;
}

export interface DataQualityFinding {
  check_id: string;
  severity: "info" | "warning" | "critical";
  dataset_id: string;
  table_name: string;
  column_name: string | null;
  affected_rows: number;
  affected_pct: number;
  explanation: string;
  remediation: string;
}

export interface DataQualityReport {
  dataset_id: string;
  table_name: string;
  quality_score: number;
  breakdown: {
    score: number;
    formula: string;
    penalties: Record<string, number>;
  };
  missing_cell_count: number;
  duplicate_row_count: number;
  findings: DataQualityFinding[];
}

export interface DatasetSummary {
  dataset_id: string;
  session_id: string;
  original_filename: string;
  table_name: string;
  file_size_bytes: number;
  sha256: string;
  row_count: number;
  column_count: number;
  missing_value_count: number;
  duplicate_row_count: number;
  quality_score: number;
  processing_status: string;
  normalization_notes: string[];
  created_at: string;
  columns: ColumnSchema[];
  preview_rows: Record<string, unknown>[];
  suggested_questions: string[];
}

export interface DatasetPreviewResponse {
  dataset_id: string;
  table_name: string;
  columns: string[];
  rows: Record<string, unknown>[];
  total_rows: number;
  limit: number;
  offset: number;
}

export interface DatasetSchemaResponse {
  dataset_id: string;
  table_name: string;
  original_filename: string;
  columns: ColumnSchema[];
  identifier_mapping: Record<string, string>;
}

export interface DatasetProfileResponse {
  dataset_id: string;
  table_name: string;
  row_count: number;
  column_count: number;
  missing_value_count: number;
  duplicate_row_count: number;
  quality_score: number;
  column_profiles: ColumnProfileDetail[];
  normalization_notes: string[];
}

export interface RelationshipSchema {
  relationship_id: string;
  session_id: string;
  left_dataset_id: string;
  left_table: string;
  left_column: string;
  right_dataset_id: string;
  right_table: string;
  right_column: string;
  cardinality: "one_to_one" | "one_to_many" | "many_to_one" | "many_to_many";
  match_ratio: number;
  confidence_score: number;
  confirmed: boolean;
  evidence: string[];
  join_risks: string[];
  created_at: string;
}

export interface DatasetUploadResponse {
  upload_mode: "partial_success";
  uploaded: DatasetSummary[];
  failed: Array<{ filename: string; code: string; message: string }>;
  detected_relationships: RelationshipSchema[];
}

export interface SqlValidationResponse {
  valid: boolean;
  normalized_sql: string | null;
  referenced_tables: string[];
  applied_limit: number | null;
  warnings: string[];
  error: string | null;
}

export interface SqlExecuteResponse {
  execution_id: string;
  validated_sql: string;
  columns: string[];
  column_types: string[];
  rows: Record<string, unknown>[];
  returned_row_count: number;
  truncated: boolean;
  execution_ms: number;
  referenced_datasets: string[];
  warnings: string[];
  cache_hit?: boolean;
  cache_key_prefix?: string | null;
}

export type ChartType = "bar" | "line" | "pie" | "scatter" | "histogram" | "box";

export interface PlotlyChartSpec {
  chart_type: ChartType;
  title: string;
  subtitle: string | null;
  data: Record<string, unknown>[];
  layout: Record<string, unknown>;
  source_columns: string[];
  point_count: number;
}

export type AnomalyMethod = "auto" | "iqr" | "mad" | "isolation_forest";
export type ConcreteAnomalyMethod = "iqr" | "mad" | "isolation_forest";
export type AnomalySeverity = "low" | "medium" | "high";

export interface AnomalyFinding {
  dataset_id: string;
  table_name: string;
  row_index: number;
  record_id: string | null;
  column_name: string;
  feature_set: string[];
  observed_value: unknown;
  expected_range: string;
  method: ConcreteAnomalyMethod;
  threshold: string;
  score: number | null;
  severity: AnomalySeverity;
  explanation: string;
  row_context: Record<string, unknown>;
}

export interface AnomalyMethodSummary {
  method: ConcreteAnomalyMethod;
  parameters: Record<string, unknown>;
  columns_evaluated: string[];
  skipped_columns: Record<string, string>;
  notes: string[];
}

export interface AnomalyDetectRequest {
  dataset_id: string;
  columns?: string[] | null;
  method?: AnomalyMethod;
  iqr_multiplier?: number;
  mad_threshold?: number;
  contamination?: number;
}

export interface UniqueAnomalousRecord {
  dataset_id: string;
  table_name: string;
  row_index: number;
  record_id: string | null;
  methods_flagged: ConcreteAnomalyMethod[];
  columns_flagged: string[];
  observed_values: Record<string, unknown>;
  highest_severity: AnomalySeverity;
  combined_reasons: string[];
  row_context: Record<string, unknown>;
}

export interface AnomalyDetectResponse {
  dataset_id: string;
  table_name: string;
  total_rows_scanned: number;
  anomaly_count: number;
  total_findings_count?: number;
  unique_anomalous_records_count?: number;
  findings_by_method?: Record<string, number>;
  findings_by_column?: Record<string, number>;
  unique_records?: UniqueAnomalousRecord[];
  method_summaries: AnomalyMethodSummary[];
  findings: AnomalyFinding[];
  charts: PlotlyChartSpec[];
  warnings: string[];
  non_error_notice?: string;
}

export type AnalyticalIntent =
  | "dataset_summary"
  | "business_question"
  | "aggregation"
  | "ranking"
  | "comparison"
  | "time_series"
  | "visualization"
  | "anomaly_detection"
  | "data_quality"
  | "sql_generation"
  | "pandas_generation"
  | "multi_dataset_analysis"
  | "contextual_follow_up"
  | "clarification_needed"
  | "out_of_scope";

export interface AnalyticalEvidence {
  datasets_used: string[];
  columns_used: string[];
  filters_applied: string[];
  calculations: string[];
  grouping_dimensions: string[];
  validated_sql: string | null;
  methodology: string;
  metric_definition?: string | null;
  truncated: boolean;
  row_count_analyzed: number;
  assumptions: string[];
  limitations: string[];
}

export interface TokenUsageSchema {
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
}

export interface ExecutionMetaSchema {
  provider: string;
  model: string | null;
  total_duration_ms: number;
  sql_execution_ms: number;
  tool_durations_ms: Record<string, number>;
  stage_durations_ms: Record<string, number>;
  retry_count: number;
  validation_failures: number;
  token_usage: TokenUsageSchema;
  status: string;
  cache_hit?: boolean;
  cache_key_prefix?: string | null;
  metric_definition?: string | null;
}

export interface ChatRequest {
  question: string;
  dataset_ids?: string[] | null;
  chart_preference?: ChartType | "auto" | "none" | null;
  previous_analysis_id?: string | null;
}

export interface ChatAnalysisResponse {
  message_id: string;
  analysis_id: string;
  session_id: string;
  intent: AnalyticalIntent;
  answer: string;
  insights: string[];
  table_columns: string[];
  table_rows: Record<string, unknown>[];
  row_count_total: number;
  truncated: boolean;
  sql: string | null;
  pandas_code: string | null;
  charts: PlotlyChartSpec[];
  anomalies: AnomalyFinding[];
  evidence: AnalyticalEvidence;
  warnings: string[];
  follow_up_suggestions: string[];
  execution_meta: ExecutionMetaSchema;
  invalidated: boolean;
}

export interface MessageItem {
  message_id: string;
  session_id: string;
  role: "user" | "assistant";
  content: string;
  analysis_id: string | null;
  response: ChatAnalysisResponse | null;
  created_at: string;
}

export interface MessageListResponse {
  messages: MessageItem[];
  total: number;
  limit: number;
  offset: number;
}

export interface ProviderStatusResponse {
  provider: string;
  model: string | null;
  configured: boolean;
  available: boolean;
  reason: string | null;
  privacy_mode: string;
}

export interface RelationshipPreviewResponse {
  relationship_id: string;
  left_table: string;
  left_column: string;
  right_table: string;
  right_column: string;
  cardinality: "one_to_one" | "one_to_many" | "many_to_one" | "many_to_many";
  confirmed: boolean;
  left_total_rows: number;
  right_total_rows: number;
  matched_joined_rows: number;
  unmatched_left_keys: number;
  unmatched_right_keys: number;
  duplicate_left_keys: number;
  duplicate_right_keys: number;
  row_multiplication_factor: number;
  aggregation_inflation_warning: string | null;
  validated_sql: string;
  columns: string[];
  rows: Record<string, unknown>[];
  truncated: boolean;
}

export interface DashboardFilterInput {
  dataset_id?: string | null;
  date_column?: string | null;
  date_from?: string | null;
  date_to?: string | null;
  dimension_column?: string | null;
  dimension_value?: string | null;
}

export interface DashboardAvailableFilter {
  dataset_id: string;
  table_name: string;
  column_name: string;
  filter_kind: "date_range" | "category";
  min_date?: string | null;
  max_date?: string | null;
  sample_values: string[];
}

export interface DashboardWidget {
  widget_id: string;
  title: string;
  widget_type: "kpi" | "chart" | "table" | "quality";
  dataset_ids: string[];
  table_names: string[];
  metric_definition: string;
  value?: number | string | null;
  formatted_value?: string | null;
  subtitle?: string | null;
  chart?: PlotlyChartSpec | null;
  rows: Record<string, unknown>[];
  columns: string[];
  validated_sql?: string | null;
  applied_filters: string[];
  methodology: string;
  warnings: string[];
  generated_at: string;
}

export interface DashboardResponse {
  dashboard_id: string;
  session_id: string;
  title: string;
  dataset_ids: string[];
  table_names: string[];
  applied_filters: string[];
  available_filters: DashboardAvailableFilter[];
  widgets: DashboardWidget[];
  insights: string[];
  warnings: string[];
  invalidated: boolean;
  generated_at: string;
  updated_at: string;
  query_count: number;
  cache_hits: number;
}

export interface SessionQualitySummaryResponse {
  session_id: string;
  dataset_count: number;
  total_rows: number;
  mean_quality_score: number | null;
  total_findings: number;
  severity_counts: Record<string, number>;
  scoring_formula: string;
  datasets: DataQualityReport[];
  cross_dataset_findings: DataQualityFinding[];
}

export type ReportFormat = "pdf" | "csv" | "markdown" | "html";

export type ReportSectionKey =
  | "executive_summary"
  | "dataset_overview"
  | "kpis"
  | "insights"
  | "charts"
  | "tables"
  | "anomalies"
  | "quality"
  | "methodology"
  | "sql"
  | "assumptions_limitations";

export interface ReportGenerateRequest {
  title: string;
  format: ReportFormat;
  dataset_ids?: string[];
  analysis_ids?: string[];
  dashboard_id?: string | null;
  include_anomalies?: boolean;
  include_quality?: boolean;
  sections?: ReportSectionKey[];
}

export interface ReportPreviewPayload {
  executive_summary: string;
  dataset_overviews: Array<Record<string, unknown>>;
  kpis: Array<Record<string, unknown>>;
  insights: string[];
  tables: Array<{ title: string; columns: string[]; rows: Record<string, unknown>[] }>;
  anomalies: Array<Record<string, unknown>>;
  quality_findings: Array<Record<string, unknown>>;
  methodology: string[];
  validated_sql: string[];
  assumptions: string[];
  limitations: string[];
}

export interface ReportArtifactSummary {
  report_id: string;
  session_id: string;
  title: string;
  format: ReportFormat;
  safe_filename: string;
  dataset_ids: string[];
  analysis_ids: string[];
  sections: ReportSectionKey[];
  size_bytes: number;
  row_count: number;
  chart_count: number;
  generation_ms: number;
  created_at: string;
  expires_at: string;
  preview?: ReportPreviewPayload | null;
  markdown_preview?: string | null;
}

export interface CacheStatsResponse {
  session_entries: number;
  session_bytes: number;
  hits: number;
  misses: number;
}

export interface ForecastPoint {
  period: string;
  actual: number | null;
  forecast: number | null;
  lower_95: number | null;
  upper_95: number | null;
  is_forecast: boolean;
}

export interface ForecastResponse {
  dataset_id: string;
  table_name: string;
  date_column: string;
  target_column: string;
  frequency: "D" | "W" | "M";
  frequency_label: string;
  method_selected: "naive" | "exponential_smoothing";
  aggregation_used: "sum" | "mean";
  observed_periods: number;
  missing_periods_filled: number;
  holdout_periods: number;
  holdout_mae: number | null;
  holdout_rmse: number | null;
  naive_baseline_rmse: number | null;
  points: ForecastPoint[];
  chart: PlotlyChartSpec;
  methodology: string;
  warnings: string[];
  limitations: string[];
}
