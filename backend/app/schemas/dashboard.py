"""Pydantic v2 schemas for schema-aware automatic dashboards and server-validated filters."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.chart import PlotlyChartSpec

DashboardWidgetType = Literal["kpi", "chart", "table", "quality"]


class DashboardFilterInput(BaseModel):
    """Server-validated filters applied to dashboard queries."""

    dataset_id: str | None = None
    date_column: str | None = None
    date_from: str | None = None
    date_to: str | None = None
    dimension_column: str | None = None
    dimension_value: str | None = None


class DashboardAvailableFilter(BaseModel):
    """Detected candidate filter dimension with safe values/date bounds."""

    dataset_id: str
    table_name: str
    column_name: str
    filter_kind: Literal["date_range", "category"]
    min_date: str | None = None
    max_date: str | None = None
    sample_values: list[str] = Field(default_factory=list)


class DashboardWidget(BaseModel):
    """Single traceable KPI or visualization widget inside an automatic dashboard."""

    widget_id: str
    title: str
    widget_type: DashboardWidgetType
    dataset_ids: list[str] = Field(default_factory=list)
    table_names: list[str] = Field(default_factory=list)
    metric_definition: str
    value: float | int | str | None = None
    formatted_value: str | None = None
    subtitle: str | None = None
    chart: PlotlyChartSpec | None = None
    rows: list[dict[str, Any]] = Field(default_factory=list)
    columns: list[str] = Field(default_factory=list)
    validated_sql: str | None = None
    applied_filters: list[str] = Field(default_factory=list)
    methodology: str
    warnings: list[str] = Field(default_factory=list)
    generated_at: str


class DashboardGenerateRequest(BaseModel):
    """Generate an automatic dashboard over one or more active session datasets."""

    dataset_ids: list[str] | None = None
    title: str | None = Field(default=None, max_length=120)
    filters: DashboardFilterInput | None = None


class DashboardRefreshRequest(BaseModel):
    """Refresh or re-filter a saved dashboard configuration."""

    filters: DashboardFilterInput | None = None


class DashboardResponse(BaseModel):
    """Full schema-aware dashboard snapshot with widgets, filters, insights, and warnings."""

    dashboard_id: str
    session_id: str
    title: str
    dataset_ids: list[str] = Field(default_factory=list)
    table_names: list[str] = Field(default_factory=list)
    applied_filters: list[str] = Field(default_factory=list)
    available_filters: list[DashboardAvailableFilter] = Field(default_factory=list)
    widgets: list[DashboardWidget] = Field(default_factory=list)
    insights: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    invalidated: bool = False
    generated_at: str
    updated_at: str
    query_count: int = 0
    cache_hits: int = 0


class DashboardListResponse(BaseModel):
    """List of saved dashboards belonging to an active session."""

    dashboards: list[DashboardResponse]
