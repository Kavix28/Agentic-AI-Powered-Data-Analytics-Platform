"""Tests for server-generated Plotly ChartBuilder specifications and validation guards."""

from __future__ import annotations

import json
import math

import pytest

from app.core.exceptions import AppError
from app.services.chart_builder import MAX_BAR_CATEGORIES, build_chart_spec


def test_build_bar_line_pie_scatter_histogram_box_charts() -> None:
    region_rows = [
        {"region": "North", "total_revenue": 215956.20},
        {"region": "South", "total_revenue": 31000.0},
    ]
    bar = build_chart_spec(
        chart_type="bar",
        columns=["region", "total_revenue"],
        rows=region_rows,
        title="Revenue by Region",
    )
    assert bar.chart_type == "bar"
    assert bar.data[0]["type"] == "bar"
    assert bar.data[0]["x"] == ["North", "South"]
    assert bar.source_columns == ["region", "total_revenue"]
    json.dumps(bar.model_dump(), allow_nan=False)

    # Deliberately supply unsorted monthly rows -> line chart must sort chronologically
    unsorted_months = [
        {"month": "2025-03", "total_revenue": 300.0},
        {"month": "2025-01", "total_revenue": 100.0},
        {"month": "2025-02", "total_revenue": 200.0},
    ]
    line = build_chart_spec(
        chart_type="line",
        columns=["month", "total_revenue"],
        rows=unsorted_months,
        title="Monthly Revenue",
    )
    assert line.chart_type == "line"
    assert list(line.data[0]["x"]) == ["2025-01", "2025-02", "2025-03"]
    assert list(line.data[0]["y"]) == [100.0, 200.0, 300.0]

    pie = build_chart_spec(
        chart_type="pie",
        columns=["region", "total_revenue"],
        rows=region_rows,
        title="Revenue Share",
    )
    assert pie.chart_type == "pie"
    assert pie.data[0]["type"] == "pie"

    scatter_rows = [
        {"quantity": 2, "revenue": 100.0},
        {"quantity": 5, "revenue": 250.0},
        {"quantity": 10, "revenue": math.nan},
    ]
    scatter = build_chart_spec(
        chart_type="scatter",
        columns=["quantity", "revenue"],
        rows=scatter_rows,
        title="Quantity vs Revenue",
    )
    assert scatter.chart_type == "scatter"
    assert scatter.point_count == 2
    json.dumps(scatter.model_dump(), allow_nan=False)

    hist = build_chart_spec(
        chart_type="histogram",
        columns=["revenue"],
        rows=[{"revenue": 10}, {"revenue": 20}, {"revenue": 35}],
        title="Revenue Histogram",
    )
    assert hist.chart_type == "histogram"

    box = build_chart_spec(
        chart_type="box",
        columns=["revenue"],
        rows=[{"revenue": 10}, {"revenue": 20}, {"revenue": 200}],
        title="Revenue Outliers",
    )
    assert box.chart_type == "box"


def test_chart_builder_rejects_invalid_inputs_and_enforces_limits() -> None:
    # Empty data rejected
    with pytest.raises(AppError) as empty_exc:
        build_chart_spec(chart_type="bar", columns=["region", "rev"], rows=[], title="Empty")
    assert empty_exc.value.code == "CHART_DATA_EMPTY"

    # Invalid column reference rejected
    with pytest.raises(AppError) as col_exc:
        build_chart_spec(
            chart_type="bar",
            columns=["region", "rev"],
            rows=[{"region": "North", "rev": 10.0}],
            x_column="nonexistent",
            y_column="rev",
            title="Bad Column",
        )
    assert col_exc.value.code == "INVALID_CHART_COLUMN"

    # Negative values rejected for pie charts
    with pytest.raises(AppError) as pie_exc:
        build_chart_spec(
            chart_type="pie",
            columns=["product", "profit"],
            rows=[
                {"product": "A", "profit": 500.0},
                {"product": "B", "profit": -50.0},
            ],
            title="Profit Share",
        )
    assert pie_exc.value.code == "INVALID_PIE_VALUES"

    # Unordered categorical strings rejected for line chart
    with pytest.raises(AppError) as line_exc:
        build_chart_spec(
            chart_type="line",
            columns=["region", "rev"],
            rows=[{"region": "North", "rev": 10}, {"region": "South", "rev": 20}],
            title="Invalid Line",
        )
    assert line_exc.value.code == "INVALID_LINE_CHART_AXIS"

    # Category cap enforced on bar chart
    many_rows = [{"cat": f"C{i}", "val": float(i + 1)} for i in range(50)]
    capped_bar = build_chart_spec(
        chart_type="bar",
        columns=["cat", "val"],
        rows=many_rows,
        title="Capped Bar",
    )
    assert capped_bar.point_count == MAX_BAR_CATEGORIES
