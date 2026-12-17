"""Pydantic v2 schemas for explainable statistical anomaly detection."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.chart import PlotlyChartSpec

AnomalyMethod = Literal["auto", "iqr", "mad", "isolation_forest"]
ConcreteAnomalyMethod = Literal["iqr", "mad", "isolation_forest"]
AnomalySeverity = Literal["low", "medium", "high"]


class AnomalyFinding(BaseModel):
    """Single explainable statistical anomaly observation."""

    dataset_id: str
    table_name: str
    row_index: int
    record_id: str | None = None
    column_name: str
    feature_set: list[str] = Field(default_factory=list)
    observed_value: Any
    expected_range: str
    method: ConcreteAnomalyMethod
    threshold: str
    score: float | None = None
    severity: AnomalySeverity
    explanation: str
    row_context: dict[str, Any] = Field(default_factory=dict)


class UniqueAnomalousRecord(BaseModel):
    """Row-level deduplicated anomaly summary keyed by stable (dataset_id, row_index)."""

    dataset_id: str
    table_name: str
    row_index: int
    record_id: str | None = None
    methods_flagged: list[ConcreteAnomalyMethod] = Field(default_factory=list)
    columns_flagged: list[str] = Field(default_factory=list)
    observed_values: dict[str, Any] = Field(default_factory=dict)
    highest_severity: AnomalySeverity
    combined_reasons: list[str] = Field(default_factory=list)
    row_context: dict[str, Any] = Field(default_factory=dict)


class AnomalyMethodSummary(BaseModel):
    """Method configuration, evaluated features, and explicit interpretive notes."""

    method: ConcreteAnomalyMethod
    parameters: dict[str, Any] = Field(default_factory=dict)
    columns_evaluated: list[str] = Field(default_factory=list)
    skipped_columns: dict[str, str] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)


class AnomalyDetectRequest(BaseModel):
    """Request parameters for deterministic anomaly detection."""

    dataset_id: str
    columns: list[str] | None = None
    method: AnomalyMethod = "auto"
    iqr_multiplier: float = Field(default=1.5, ge=0.5, le=10.0)
    mad_threshold: float = Field(default=3.5, ge=1.0, le=20.0)
    contamination: float = Field(default=0.05, gt=0.0, le=0.4)


class AnomalyDetectResponse(BaseModel):
    """Structured anomaly detection output with method summaries, deduplicated records, and charts."""

    dataset_id: str
    table_name: str
    total_rows_scanned: int
    anomaly_count: int
    total_findings_count: int = 0
    unique_anomalous_records_count: int = 0
    findings_by_method: dict[str, int] = Field(default_factory=dict)
    findings_by_column: dict[str, int] = Field(default_factory=dict)
    unique_records: list[UniqueAnomalousRecord] = Field(default_factory=list)
    method_summaries: list[AnomalyMethodSummary] = Field(default_factory=list)
    findings: list[AnomalyFinding] = Field(default_factory=list)
    charts: list[PlotlyChartSpec] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    non_error_notice: str = (
        "Statistical outliers indicate unusual distributions relative to sample bounds, "
        "not confirmed errors or fraud."
    )
