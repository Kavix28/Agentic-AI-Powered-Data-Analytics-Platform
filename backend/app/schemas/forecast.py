"""Pydantic v2 schemas for deterministic statistical time-series forecasting."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.chart import PlotlyChartSpec

ForecastMethod = Literal["auto", "naive", "exponential_smoothing"]
ForecastAggregation = Literal["auto", "sum", "mean"]


class ForecastPoint(BaseModel):
    """Single historical or projected period point."""

    period: str
    actual: float | None = None
    forecast: float | None = None
    lower_95: float | None = None
    upper_95: float | None = None
    is_forecast: bool


class ForecastRequest(BaseModel):
    """Request parameters for deterministic statistical forecasting."""

    dataset_id: str
    date_column: str | None = None
    target_column: str | None = None
    horizon: int = Field(default=6, ge=1, le=24)
    aggregation: ForecastAggregation = "auto"
    method: ForecastMethod = "auto"


class ForecastResponse(BaseModel):
    """Evaluated deterministic time-series forecast response."""

    dataset_id: str
    table_name: str
    date_column: str
    target_column: str
    frequency: Literal["D", "W", "M"]
    frequency_label: str
    method_selected: Literal["naive", "exponential_smoothing"]
    aggregation_used: Literal["sum", "mean"]
    observed_periods: int
    missing_periods_filled: int
    holdout_periods: int
    holdout_mae: float | None = None
    holdout_rmse: float | None = None
    naive_baseline_rmse: float | None = None
    points: list[ForecastPoint] = Field(default_factory=list)
    chart: PlotlyChartSpec
    methodology: str
    warnings: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
