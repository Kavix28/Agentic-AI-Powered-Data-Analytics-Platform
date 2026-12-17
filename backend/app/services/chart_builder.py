"""Server-generated, JSON-safe Plotly chart specification builder."""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any

import plotly.graph_objects as go

from app.core.exceptions import AppError
from app.schemas.chart import ChartType, PlotlyChartSpec
from app.services.profiler import json_safe

# Accessible colorblind-friendly palette (Okabe-Ito inspired)
ACCESSIBLE_PALETTE = [
    "#2563eb",
    "#0d9488",
    "#d97706",
    "#7c3aed",
    "#db2777",
    "#059669",
    "#dc2626",
    "#0284c7",
]

MAX_BAR_CATEGORIES = 30
MAX_PIE_SLICES = 15
MAX_PLOT_POINTS = 500


def _sanitize_plotly_obj(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {str(k): _sanitize_plotly_obj(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_sanitize_plotly_obj(item) for item in obj]
    return json_safe(obj)


def _is_numeric(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val))


def _try_parse_temporal(val: Any) -> datetime | None:
    if val is None:
        return None
    s = str(val).strip()
    for fmt in ("%Y-%m", "%Y-%m-%d", "%Y/%m/%d", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(s[:19], fmt)
        except ValueError:
            continue
    return None


def _auto_detect_axes(
    columns: list[str],
    rows: list[dict[str, Any]],
) -> tuple[str | None, str | None, list[str]]:
    if not rows or not columns:
        return None, None, []
    numeric_cols = [c for c in columns if any(_is_numeric(r.get(c)) for r in rows)]
    non_numeric_cols = [c for c in columns if c not in numeric_cols]
    x_col = non_numeric_cols[0] if non_numeric_cols else columns[0]
    y_col = numeric_cols[0] if numeric_cols else None
    if x_col == y_col and len(numeric_cols) >= 2:
        y_col = numeric_cols[1]
    return x_col, y_col, numeric_cols


def build_chart_spec(
    *,
    chart_type: ChartType | str,
    columns: list[str],
    rows: list[dict[str, Any]],
    title: str,
    x_column: str | None = None,
    y_column: str | None = None,
    subtitle: str | None = None,
) -> PlotlyChartSpec:
    """Validate result columns/values and construct a JSON-safe Plotly chart specification."""
    if not rows or not columns:
        raise AppError(
            status_code=400,
            code="CHART_DATA_EMPTY",
            message="Cannot generate a chart from an empty result set.",
        )

    auto_x, auto_y, numeric_cols = _auto_detect_axes(columns, rows)
    resolved_x = x_column or auto_x
    resolved_y = y_column or auto_y

    if resolved_x and resolved_x not in columns:
        raise AppError(
            status_code=400,
            code="INVALID_CHART_COLUMN",
            message=f"Chart X column '{resolved_x}' was not found in query results.",
        )
    if resolved_y and resolved_y not in columns:
        raise AppError(
            status_code=400,
            code="INVALID_CHART_COLUMN",
            message=f"Chart Y column '{resolved_y}' was not found in query results.",
        )

    if chart_type == "auto":
        # Infer sensible default chart type from shape
        if len(rows) == 1:
            raise AppError(
                status_code=400,
                code="CHART_NOT_APPLICABLE",
                message="Single-row summary does not require a multi-point chart.",
            )
        if resolved_x and any(_try_parse_temporal(r.get(resolved_x)) is not None for r in rows[:5]):
            chart_type = "line"
        elif len(numeric_cols) >= 2 and resolved_x in numeric_cols and resolved_y in numeric_cols:
            chart_type = "scatter"
        elif resolved_y is not None:
            chart_type = "bar"
        else:
            raise AppError(
                status_code=400,
                code="CHART_NOT_APPLICABLE",
                message="No numeric measure column found to chart.",
            )

    if chart_type not in {"bar", "line", "pie", "scatter", "histogram", "box"}:
        raise AppError(
            status_code=400,
            code="INVALID_CHART_TYPE",
            message=f"Unsupported chart type '{chart_type}'.",
        )

    fig = go.Figure()
    source_cols: list[str] = []

    if chart_type == "bar":
        if not resolved_x or not resolved_y:
            raise AppError(
                status_code=400,
                code="INVALID_CHART_DATA",
                message="Bar chart requires X and Y columns.",
            )
        sliced = rows[:MAX_BAR_CATEGORIES]
        x_vals = [str(r.get(resolved_x, "")) for r in sliced]
        y_vals = [float(r[resolved_y]) if _is_numeric(r.get(resolved_y)) else 0.0 for r in sliced]
        fig.add_trace(
            go.Bar(
                x=x_vals,
                y=y_vals,
                marker_color=ACCESSIBLE_PALETTE[0],
                name=resolved_y,
                hovertemplate=f"{resolved_x}: %{{x}}<br>{resolved_y}: %{{y:,.2f}}<extra></extra>",
            )
        )
        fig.update_layout(xaxis_title=resolved_x, yaxis_title=resolved_y)
        source_cols = [resolved_x, resolved_y]
        point_count = len(sliced)

    elif chart_type == "line":
        if not resolved_x or not resolved_y:
            raise AppError(
                status_code=400,
                code="INVALID_CHART_DATA",
                message="Line chart requires X and Y columns.",
            )
        sliced = rows[:MAX_PLOT_POINTS]
        parsed_dates = [_try_parse_temporal(r.get(resolved_x)) for r in sliced]
        if all(dt is not None for dt in parsed_dates):
            paired = sorted(zip(parsed_dates, sliced, strict=True), key=lambda item: item[0])  # type: ignore[arg-type]
            ordered_rows = [item[1] for item in paired]
        elif all(_is_numeric(r.get(resolved_x)) for r in sliced):
            ordered_rows = sorted(sliced, key=lambda r: float(r[resolved_x]))
        else:
            raise AppError(
                status_code=400,
                code="INVALID_LINE_CHART_AXIS",
                message="Line charts require an ordered numeric or date/time X axis.",
            )
        x_vals = [r.get(resolved_x) for r in ordered_rows]
        y_vals = [float(r[resolved_y]) if _is_numeric(r.get(resolved_y)) else None for r in ordered_rows]
        fig.add_trace(
            go.Scatter(
                x=x_vals,
                y=y_vals,
                mode="lines+markers",
                line={"color": ACCESSIBLE_PALETTE[0], "width": 2.5},
                marker={"size": 7, "color": ACCESSIBLE_PALETTE[1]},
                name=resolved_y,
                hovertemplate=f"{resolved_x}: %{{x}}<br>{resolved_y}: %{{y:,.2f}}<extra></extra>",
            )
        )
        fig.update_layout(xaxis_title=resolved_x, yaxis_title=resolved_y)
        source_cols = [resolved_x, resolved_y]
        point_count = len(ordered_rows)

    elif chart_type == "pie":
        if not resolved_x or not resolved_y:
            raise AppError(
                status_code=400,
                code="INVALID_CHART_DATA",
                message="Pie chart requires label and value columns.",
            )
        if len(rows) > MAX_PIE_SLICES:
            raise AppError(
                status_code=400,
                code="INVALID_PIE_CHART",
                message=f"Pie chart supports at most {MAX_PIE_SLICES} categories (got {len(rows)}).",
            )
        labels = [str(r.get(resolved_x, "")) for r in rows]
        values = [float(r[resolved_y]) if _is_numeric(r.get(resolved_y)) else 0.0 for r in rows]
        if any(v < 0 for v in values) or sum(values) <= 0:
            raise AppError(
                status_code=400,
                code="INVALID_PIE_VALUES",
                message="Pie charts cannot represent negative or zero-sum values.",
            )
        fig.add_trace(
            go.Pie(
                labels=labels,
                values=values,
                hole=0.35,
                marker={"colors": ACCESSIBLE_PALETTE},
                hovertemplate=(
                    f"{resolved_x}: %{{label}}<br>{resolved_y}: %{{value:,.2f}} (%{{percent}})<extra></extra>"
                ),
            )
        )
        source_cols = [resolved_x, resolved_y]
        point_count = len(rows)

    elif chart_type == "scatter":
        if len(numeric_cols) < 2 and (not resolved_x or not resolved_y):
            raise AppError(
                status_code=400,
                code="INVALID_SCATTER_DATA",
                message="Scatter plots require two numeric columns.",
            )
        sx = x_column or numeric_cols[0]
        sy = y_column or (numeric_cols[1] if len(numeric_cols) >= 2 else resolved_y)
        if not sx or not sy or sx not in columns or sy not in columns:
            raise AppError(
                status_code=400,
                code="INVALID_CHART_COLUMN",
                message="Valid numeric X/Y columns required.",
            )
        sliced = rows[:MAX_PLOT_POINTS]
        x_vals = [float(r[sx]) for r in sliced if _is_numeric(r.get(sx)) and _is_numeric(r.get(sy))]
        y_vals = [float(r[sy]) for r in sliced if _is_numeric(r.get(sx)) and _is_numeric(r.get(sy))]
        if not x_vals:
            raise AppError(
                status_code=400,
                code="INVALID_SCATTER_DATA",
                message="Scatter plot requires numeric points.",
            )
        fig.add_trace(
            go.Scatter(
                x=x_vals,
                y=y_vals,
                mode="markers",
                marker={"size": 8, "color": ACCESSIBLE_PALETTE[0], "opacity": 0.8},
                name=f"{sy} vs {sx}",
                hovertemplate=f"{sx}: %{{x:,.2f}}<br>{sy}: %{{y:,.2f}}<extra></extra>",
            )
        )
        fig.update_layout(xaxis_title=sx, yaxis_title=sy)
        source_cols = [sx, sy]
        point_count = len(x_vals)

    elif chart_type == "histogram":
        target = y_column or x_column or (numeric_cols[0] if numeric_cols else None)
        if not target or target not in columns:
            raise AppError(
                status_code=400,
                code="INVALID_CHART_COLUMN",
                message="Histogram requires a numeric column.",
            )
        sliced = rows[:MAX_PLOT_POINTS]
        vals = [float(r[target]) for r in sliced if _is_numeric(r.get(target))]
        if not vals:
            raise AppError(
                status_code=400,
                code="INVALID_CHART_DATA",
                message="Histogram requires numeric values.",
            )
        fig.add_trace(go.Histogram(x=vals, marker_color=ACCESSIBLE_PALETTE[0], name=target))
        fig.update_layout(xaxis_title=target, yaxis_title="Frequency")
        source_cols = [target]
        point_count = len(vals)

    elif chart_type == "box":
        target = y_column or x_column or (numeric_cols[0] if numeric_cols else None)
        if not target or target not in columns:
            raise AppError(
                status_code=400,
                code="INVALID_CHART_COLUMN",
                message="Box plot requires a numeric column.",
            )
        sliced = rows[:MAX_PLOT_POINTS]
        vals = [float(r[target]) for r in sliced if _is_numeric(r.get(target))]
        if not vals:
            raise AppError(
                status_code=400,
                code="INVALID_CHART_DATA",
                message="Box plot requires numeric values.",
            )
        fig.add_trace(go.Box(y=vals, marker_color=ACCESSIBLE_PALETTE[3], name=target, boxpoints="outliers"))
        fig.update_layout(yaxis_title=target)
        source_cols = [target]
        point_count = len(vals)

    fig.update_layout(
        title=title,
        autosize=True,
        margin={"l": 48, "r": 24, "t": 52, "b": 48},
        showlegend=chart_type in {"pie", "line"},
    )
    plotly_json = _sanitize_plotly_obj(fig.to_plotly_json())
    return PlotlyChartSpec(
        chart_type=chart_type,  # type: ignore[arg-type]
        title=title,
        subtitle=subtitle,
        data=plotly_json.get("data", []),
        layout=plotly_json.get("layout", {}),
        source_columns=source_cols,
        point_count=point_count,
    )
