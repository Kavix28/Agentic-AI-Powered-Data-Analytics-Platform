"""Deterministic statistical time-series forecasting with chronological holdout evaluation."""

from __future__ import annotations

import math
from typing import Literal

import numpy as np
import pandas as pd

from app.core.config import Settings
from app.core.exceptions import AppError
from app.repositories.dataset_repo import DatasetRepository
from app.schemas.chart import PlotlyChartSpec
from app.schemas.forecast import ForecastPoint, ForecastRequest, ForecastResponse
from app.services.csv_ingestion import CsvIngestionService

_MIN_PERIODS_REQUIRED = 6


def _holt_fit_forecast(
    train: list[float],
    horizon: int,
    *,
    alpha: float,
    beta: float,
) -> tuple[list[float], list[float]]:
    """Run Holt linear exponential smoothing returning fitted in-sample values + horizon predictions."""
    if len(train) == 1:
        val = float(train[0])
        return [val], [val] * horizon
    level = float(train[0])
    trend = float(train[1] - train[0])
    fitted: list[float] = [level]
    for idx in range(1, len(train)):
        prev_level = level
        val = float(train[idx])
        one_step = prev_level + trend
        fitted.append(one_step)
        level = alpha * val + (1.0 - alpha) * (prev_level + trend)
        trend = beta * (level - prev_level) + (1.0 - beta) * trend
    forecasts = [round(level + (h + 1) * trend, 4) for h in range(horizon)]
    return fitted, forecasts


def _naive_forecast(train: list[float], horizon: int) -> tuple[list[float], list[float]]:
    last = float(train[-1])
    fitted = [float(train[0])] + [float(train[i - 1]) for i in range(1, len(train))]
    return fitted, [round(last, 4)] * horizon


def _mae_rmse(actuals: list[float], preds: list[float]) -> tuple[float, float]:
    errs = [a - p for a, p in zip(actuals, preds, strict=True)]
    mae = float(np.mean(np.abs(errs)))
    rmse = float(math.sqrt(np.mean(np.square(errs))))
    return round(mae, 3), round(rmse, 3)


class ForecastingService:
    """Deterministic time-series forecasting without LLM numeric hallucination."""

    def __init__(
        self,
        *,
        dataset_repo: DatasetRepository,
        ingestion_service: CsvIngestionService,
        settings: Settings,
    ) -> None:
        self._dataset_repo = dataset_repo
        self._ingestion = ingestion_service
        self._settings = settings

    def forecast(self, session_id: str, req: ForecastRequest) -> ForecastResponse:
        rec = self._dataset_repo.get(session_id, req.dataset_id)
        if rec is None:
            raise AppError(
                status_code=404,
                code="DATASET_NOT_FOUND",
                message=f"Dataset '{req.dataset_id}' was not found in this session.",
            )
        cols = self._dataset_repo.get_columns(session_id, rec.id)
        by_name = {c.column_name: c for c in cols}

        date_col = req.date_column or next(
            (c.column_name for c in cols if c.logical_type in ("date", "datetime")), None
        )
        if (
            not date_col
            or date_col not in by_name
            or by_name[date_col].logical_type not in ("date", "datetime")
        ):
            raise AppError(
                status_code=400,
                code="FORECAST_INVALID_COLUMNS",
                message="Dataset lacks a valid parsed date or datetime column for forecasting.",
            )

        target_col = req.target_column or next(
            (
                c.column_name
                for c in cols
                if c.logical_type in ("integer", "float") and c.classification != "identifier"
            ),
            None,
        )
        if (
            not target_col
            or target_col not in by_name
            or by_name[target_col].logical_type not in ("integer", "float")
        ):
            raise AppError(
                status_code=400,
                code="FORECAST_INVALID_COLUMNS",
                message="Dataset lacks an eligible numeric target column for forecasting.",
            )

        horizon = min(req.horizon, self._settings.max_forecast_horizon)
        df = self._ingestion.load_typed_dataframe(rec)
        work = df[[date_col, target_col]].copy()
        work[date_col] = pd.to_datetime(work[date_col], errors="coerce")
        work[target_col] = pd.to_numeric(work[target_col], errors="coerce")
        work = work.dropna(subset=[date_col, target_col]).sort_values(date_col)
        if work.empty or work[date_col].nunique() < _MIN_PERIODS_REQUIRED:
            raise AppError(
                status_code=400,
                code="INSUFFICIENT_TIME_SERIES_DATA",
                message=(
                    f"Forecasting requires at least {_MIN_PERIODS_REQUIRED} distinct timestamped periods; "
                    f"found {int(work[date_col].nunique())}."
                ),
            )

        # Detect calendar frequency robustly across unique sorted timestamps
        uniq_dates = pd.Series(sorted(work[date_col].unique()))
        diffs = uniq_dates.diff().dropna().dt.days
        median_gap = float(diffs.median()) if not diffs.empty else 30.0
        # Also detect whether dates span multiple months cleanly
        span_days = float((uniq_dates.iloc[-1] - uniq_dates.iloc[0]).days)
        if median_gap >= 20 or span_days >= 150:
            freq, freq_label, pd_rule, fmt = "M", "Monthly", "MS", "%Y-%m"
        elif median_gap >= 5:
            freq, freq_label, pd_rule, fmt = "W", "Weekly", "W-MON", "%Y-%m-%d"
        else:
            freq, freq_label, pd_rule, fmt = "D", "Daily", "D", "%Y-%m-%d"

        agg_used: str = req.aggregation
        if agg_used == "auto":
            cname = target_col.lower()
            agg_used = (
                "mean"
                if any(tok in cname for tok in ("price", "rate", "pct", "ratio", "score", "margin"))
                else "sum"
            )

        indexed = work.set_index(date_col)[target_col]
        grouped = indexed.resample(pd_rule).mean() if agg_used == "mean" else indexed.resample(pd_rule).sum()
        # Distinguish zero vs genuinely missing periods when resampling
        counts = indexed.resample(pd_rule).count()
        missing_filled = int((counts == 0).sum())
        if agg_used == "mean" and missing_filled > 0:
            grouped = grouped.ffill()

        periods = [idx.strftime(fmt) for idx in grouped.index]
        values = [round(float(v), 2) for v in grouped.tolist()]
        if len(values) < _MIN_PERIODS_REQUIRED:
            raise AppError(
                status_code=400,
                code="INSUFFICIENT_TIME_SERIES_DATA",
                message=(
                    f"Only {len(values)} aggregated {freq_label.lower()} period(s) available; "
                    f"minimum {_MIN_PERIODS_REQUIRED} required."
                ),
            )

        warnings: list[str] = []
        if missing_filled > 0:
            warnings.append(
                f"Detected and filled {missing_filled} missing {freq_label.lower()} "
                "interval(s) during chronological alignment."
            )

        # Chronological holdout evaluation
        holdout_n = min(3, max(1, len(values) // 4)) if len(values) >= 8 else 0
        best_alpha, best_beta = 0.4, 0.15
        holdout_mae: float | None = None
        holdout_rmse: float | None = None
        naive_rmse: float | None = None
        chosen_method: Literal["naive", "exponential_smoothing"] = "exponential_smoothing"

        if holdout_n >= 1:
            train_vals = values[:-holdout_n]
            test_vals = values[-holdout_n:]
            _, naive_preds = _naive_forecast(train_vals, holdout_n)
            naive_mae, naive_rmse_val = _mae_rmse(test_vals, naive_preds)
            naive_rmse = naive_rmse_val

            best_exp_rmse = float("inf")
            best_exp_mae = float("inf")
            for a in (0.2, 0.4, 0.6, 0.8):
                for b in (0.05, 0.15, 0.3):
                    _, preds = _holt_fit_forecast(train_vals, holdout_n, alpha=a, beta=b)
                    mae_val, rmse_val = _mae_rmse(test_vals, preds)
                    if rmse_val < best_exp_rmse:
                        best_exp_rmse = rmse_val
                        best_exp_mae = mae_val
                        best_alpha, best_beta = a, b

            if req.method == "naive":
                chosen_method = "naive"
                holdout_mae, holdout_rmse = naive_mae, naive_rmse_val
            elif req.method == "exponential_smoothing":
                chosen_method = "exponential_smoothing"
                holdout_mae, holdout_rmse = best_exp_mae, best_exp_rmse
            else:
                if best_exp_rmse <= naive_rmse_val:
                    chosen_method = "exponential_smoothing"
                    holdout_mae, holdout_rmse = best_exp_mae, best_exp_rmse
                else:
                    chosen_method = "naive"
                    holdout_mae, holdout_rmse = naive_mae, naive_rmse_val
        else:
            chosen_method = "naive" if req.method == "naive" else "exponential_smoothing"
            warnings.append(
                "Series has < 8 periods; skipped chronological holdout split "
                "and used full-series residual estimate."
            )

        # Final fit on full history
        if chosen_method == "naive":
            fitted, future_vals = _naive_forecast(values, horizon)
        else:
            fitted, future_vals = _holt_fit_forecast(values, horizon, alpha=best_alpha, beta=best_beta)

        residuals = [v - f for v, f in zip(values[1:], fitted[1:], strict=True)]
        res_std = float(np.std(residuals, ddof=1)) if len(residuals) >= 3 else None

        last_ts = grouped.index[-1]
        future_index = pd.date_range(start=last_ts, periods=horizon + 1, freq=pd_rule)[1:]
        future_periods = [idx.strftime(fmt) for idx in future_index]

        points: list[ForecastPoint] = []
        for p, v in zip(periods, values, strict=True):
            points.append(ForecastPoint(period=p, actual=round(v, 2), is_forecast=False))

        for step, (fp, fv) in enumerate(zip(future_periods, future_vals, strict=True), start=1):
            low = high = None
            if res_std is not None and math.isfinite(res_std):
                margin = 1.96 * res_std * math.sqrt(step)
                low = round(fv - margin, 2)
                high = round(fv + margin, 2)
            points.append(
                ForecastPoint(
                    period=fp,
                    forecast=round(fv, 2),
                    lower_95=low,
                    upper_95=high,
                    is_forecast=True,
                )
            )

        hist_x = [pt.period for pt in points if not pt.is_forecast]
        hist_y = [pt.actual for pt in points if not pt.is_forecast]
        fc_x = [hist_x[-1], *[pt.period for pt in points if pt.is_forecast]]
        fc_y = [hist_y[-1], *[pt.forecast for pt in points if pt.is_forecast]]

        traces: list[dict[str, object]] = [
            {
                "type": "scatter",
                "mode": "lines+markers",
                "name": "Historical Observed",
                "x": hist_x,
                "y": hist_y,
                "line": {"color": "#14B8A6", "width": 2.5},
            },
            {
                "type": "scatter",
                "mode": "lines+markers",
                "name": f"Forecast ({chosen_method.replace('_', ' ')})",
                "x": fc_x,
                "y": fc_y,
                "line": {"color": "#6366F1", "dash": "dash", "width": 2.5},
            },
        ]
        if all(pt.lower_95 is not None and pt.upper_95 is not None for pt in points if pt.is_forecast):
            fc_pts = [pt for pt in points if pt.is_forecast]
            traces.append(
                {
                    "type": "scatter",
                    "mode": "lines",
                    "name": "Upper 95% Interval",
                    "x": [p.period for p in fc_pts],
                    "y": [p.upper_95 for p in fc_pts],
                    "line": {"width": 0, "color": "rgba(99, 102, 241, 0.2)"},
                    "showlegend": False,
                }
            )
            traces.append(
                {
                    "type": "scatter",
                    "mode": "lines",
                    "name": "95% Empirical Interval",
                    "x": [p.period for p in fc_pts],
                    "y": [p.lower_95 for p in fc_pts],
                    "fill": "tonexty",
                    "fillcolor": "rgba(99, 102, 241, 0.14)",
                    "line": {"width": 0, "color": "rgba(99, 102, 241, 0.2)"},
                }
            )

        chart = PlotlyChartSpec(
            chart_type="line",
            title=f"{target_col} ({freq_label}) — Historical vs {horizon}-Period Forecast",
            subtitle=f"Selected model: {chosen_method} (alpha={best_alpha}, beta={best_beta})",
            data=traces,  # type: ignore[arg-type]
            layout={
                "xaxis": {"title": date_col},
                "yaxis": {"title": f"{agg_used}({target_col})"},
            },
            source_columns=[date_col, target_col],
            point_count=len(points),
        )

        methodology = (
            f"Aggregated '{target_col}' ({agg_used}) by {freq_label.lower()} periods over '{date_col}', "
            f"evaluated chronological holdout ({holdout_n} period(s)) between naive baseline and "
            f"Holt exponential smoothing (alpha={best_alpha}, beta={best_beta})."
        )
        limitations = [
            "Forecasts extrapolate historical trend components only and do not model external shocks.",
            "95% intervals use empirical in-sample residual error assuming normal residuals.",
        ]

        return ForecastResponse(
            dataset_id=rec.id,
            table_name=rec.table_name,
            date_column=date_col,
            target_column=target_col,
            frequency=freq,  # type: ignore[arg-type]
            frequency_label=freq_label,
            method_selected=chosen_method,
            aggregation_used=agg_used,  # type: ignore[arg-type]
            observed_periods=len(values),
            missing_periods_filled=missing_filled,
            holdout_periods=holdout_n,
            holdout_mae=holdout_mae,
            holdout_rmse=holdout_rmse,
            naive_baseline_rmse=naive_rmse,
            points=points,
            chart=chart,
            methodology=methodology,
            warnings=warnings,
            limitations=limitations,
        )
