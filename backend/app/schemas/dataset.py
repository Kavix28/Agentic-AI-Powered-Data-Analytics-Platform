"""Pydantic v2 schemas for dataset ingestion, schema inference, profiling, and data quality."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

LogicalType = Literal["integer", "float", "boolean", "string", "date", "datetime", "mixed", "unknown"]
ColumnClassification = Literal["numeric", "categorical", "temporal", "boolean", "identifier", "unknown"]
QualitySeverity = Literal["info", "warning", "critical"]


class ColumnSchema(BaseModel):
    """Inferred metadata for a single dataset column."""

    column_id: str
    ordinal_position: int
    original_name: str
    column_name: str
    logical_type: LogicalType
    physical_type: str
    classification: ColumnClassification
    nullable: bool
    missing_count: int
    missing_pct: float
    unique_count: int
    sample_values: list[Any] = Field(default_factory=list)
    date_parsing_confidence: float | None = None
    ambiguous_date_format: bool = False


class NumericColumnStats(BaseModel):
    """Descriptive statistics for numeric columns."""

    count: int
    min: float | None = None
    max: float | None = None
    mean: float | None = None
    median: float | None = None
    std: float | None = None
    sum: float | None = None
    q25: float | None = None
    q50: float | None = None
    q75: float | None = None
    missing_pct: float


class CategoryFrequency(BaseModel):
    """Single category entry inside a bounded frequency distribution."""

    value: str
    count: int
    pct: float


class CategoricalColumnStats(BaseModel):
    """Descriptive statistics for string, identifier, categorical, or boolean columns."""

    unique_count: int
    cardinality_ratio: float
    top_categories: list[CategoryFrequency] = Field(default_factory=list)
    missing_pct: float


class TemporalColumnStats(BaseModel):
    """Descriptive statistics for date or datetime columns."""

    earliest: str | None = None
    latest: str | None = None
    invalid_count: int = 0
    missing_pct: float


class ColumnProfileDetail(BaseModel):
    """Full column-level profile entry."""

    column_name: str
    original_name: str
    logical_type: LogicalType
    classification: ColumnClassification
    numeric_stats: NumericColumnStats | None = None
    categorical_stats: CategoricalColumnStats | None = None
    temporal_stats: TemporalColumnStats | None = None


class DataQualityFinding(BaseModel):
    """Structured deterministic data quality observation."""

    check_id: str
    severity: QualitySeverity
    dataset_id: str
    table_name: str
    column_name: str | None = None
    affected_rows: int
    affected_pct: float
    explanation: str
    remediation: str


class DataQualityScoreBreakdown(BaseModel):
    """Transparent deterministic quality score breakdown."""

    score: float
    formula: str
    penalties: dict[str, float] = Field(default_factory=dict)


class DataQualityReport(BaseModel):
    """Complete dataset quality report."""

    dataset_id: str
    table_name: str
    quality_score: float
    breakdown: DataQualityScoreBreakdown
    missing_cell_count: int
    duplicate_row_count: int
    findings: list[DataQualityFinding] = Field(default_factory=list)


class SessionQualitySummaryResponse(BaseModel):
    """Aggregated quality diagnostics and cross-dataset referential checks for a session."""

    session_id: str
    dataset_count: int
    total_rows: int
    mean_quality_score: float | None = None
    total_findings: int = 0
    severity_counts: dict[str, int] = Field(default_factory=dict)
    scoring_formula: str
    datasets: list[DataQualityReport] = Field(default_factory=list)
    cross_dataset_findings: list[DataQualityFinding] = Field(default_factory=list)


class DatasetSummary(BaseModel):
    """Summary metadata and initial preview for a registered dataset."""

    dataset_id: str
    session_id: str
    original_filename: str
    table_name: str
    file_size_bytes: int
    sha256: str
    row_count: int
    column_count: int
    missing_value_count: int
    duplicate_row_count: int
    quality_score: float
    processing_status: str = "ready"
    normalization_notes: list[str] = Field(default_factory=list)
    created_at: str
    columns: list[ColumnSchema] = Field(default_factory=list)
    preview_rows: list[dict[str, Any]] = Field(default_factory=list)
    suggested_questions: list[str] = Field(default_factory=list)


class DatasetListResponse(BaseModel):
    """List of datasets within the active session."""

    datasets: list[DatasetSummary]


class DatasetSchemaResponse(BaseModel):
    """Dataset column schema and deterministic identifier mapping."""

    dataset_id: str
    table_name: str
    original_filename: str
    columns: list[ColumnSchema]
    identifier_mapping: dict[str, str]


class DatasetPreviewResponse(BaseModel):
    """Paginated row preview using original column names."""

    dataset_id: str
    table_name: str
    columns: list[str]
    rows: list[dict[str, Any]]
    total_rows: int
    limit: int
    offset: int


class DatasetProfileResponse(BaseModel):
    """Full dataset descriptive statistics profile."""

    dataset_id: str
    table_name: str
    row_count: int
    column_count: int
    missing_value_count: int
    duplicate_row_count: int
    quality_score: float
    column_profiles: list[ColumnProfileDetail]
    normalization_notes: list[str] = Field(default_factory=list)


class UploadFailureItem(BaseModel):
    """Per-file failure entry during multi-file CSV upload."""

    filename: str
    code: str
    message: str


class DatasetUploadResponse(BaseModel):
    """Multi-file upload response communicating per-file successes and rejections."""

    upload_mode: Literal["partial_success"] = "partial_success"
    uploaded: list[DatasetSummary] = Field(default_factory=list)
    failed: list[UploadFailureItem] = Field(default_factory=list)
    detected_relationships: list[dict[str, Any]] = Field(default_factory=list)
