"""Pydantic v2 schemas for server-generated Plotly chart specifications."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

ChartType = Literal["bar", "line", "pie", "scatter", "histogram", "box"]


class PlotlyChartSpec(BaseModel):
    """JSON-safe Plotly figure payload validated against executed query outputs."""

    chart_type: ChartType
    title: str
    subtitle: str | None = None
    data: list[dict[str, Any]] = Field(default_factory=list)
    layout: dict[str, Any] = Field(default_factory=dict)
    source_columns: list[str] = Field(default_factory=list)
    point_count: int = 0
