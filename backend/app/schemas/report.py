"""Pydantic v2 schemas for deterministic analytical report assembly and export."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

ReportFormat = Literal["pdf", "csv", "markdown", "html"]
ReportSectionKey = Literal[
    "executive_summary",
    "dataset_overview",
    "kpis",
    "insights",
    "charts",
    "tables",
    "anomalies",
    "quality",
    "methodology",
    "sql",
    "assumptions_limitations",
]

ALL_REPORT_SECTIONS: tuple[ReportSectionKey, ...] = (
    "executive_summary",
    "dataset_overview",
    "kpis",
    "insights",
    "charts",
    "tables",
    "anomalies",
    "quality",
    "methodology",
    "sql",
    "assumptions_limitations",
)


class ReportGenerateRequest(BaseModel):
    """Request to deterministically compile an analytical report from session artifacts."""

    title: str = Field(default="DataLens AI Analytical Report", min_length=1, max_length=140)
    format: ReportFormat = "pdf"
    dataset_ids: list[str] = Field(default_factory=list)
    analysis_ids: list[str] = Field(default_factory=list)
    dashboard_id: str | None = None
    include_anomalies: bool = False
    include_quality: bool = True
    sections: list[ReportSectionKey] = Field(default_factory=lambda: list(ALL_REPORT_SECTIONS))


class ReportPreviewPayload(BaseModel):
    """Structured preview sections compiled deterministically without leaking secrets."""

    executive_summary: str
    dataset_overviews: list[dict[str, Any]] = Field(default_factory=list)
    kpis: list[dict[str, Any]] = Field(default_factory=list)
    insights: list[str] = Field(default_factory=list)
    tables: list[dict[str, Any]] = Field(default_factory=list)
    anomalies: list[dict[str, Any]] = Field(default_factory=list)
    quality_findings: list[dict[str, Any]] = Field(default_factory=list)
    methodology: list[str] = Field(default_factory=list)
    validated_sql: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class ReportArtifactSummary(BaseModel):
    """Metadata and optional preview for a generated session report."""

    report_id: str
    session_id: str
    title: str
    format: ReportFormat
    safe_filename: str
    dataset_ids: list[str] = Field(default_factory=list)
    analysis_ids: list[str] = Field(default_factory=list)
    sections: list[ReportSectionKey] = Field(default_factory=list)
    size_bytes: int
    row_count: int
    chart_count: int
    generation_ms: int
    created_at: str
    expires_at: str
    preview: ReportPreviewPayload | None = None
    markdown_preview: str | None = None


class ReportListResponse(BaseModel):
    """List of reports generated in the active session."""

    reports: list[ReportArtifactSummary]
