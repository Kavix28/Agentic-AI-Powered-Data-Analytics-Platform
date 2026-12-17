"""Schema-aware deterministic automatic dashboard generator."""

from __future__ import annotations

import hashlib
import math
import re
from typing import Any

from app.core.config import Settings
from app.core.exceptions import AppError
from app.core.ids import generate_id, utc_now_iso
from app.repositories.conversation_repo import ConversationRepository
from app.repositories.dashboard_repo import DashboardRepository
from app.repositories.dataset_repo import DatasetRecord, DatasetRepository
from app.schemas.dashboard import (
    DashboardAvailableFilter,
    DashboardFilterInput,
    DashboardGenerateRequest,
    DashboardResponse,
    DashboardWidget,
)
from app.schemas.dataset import ColumnSchema, DatasetProfileResponse
from app.services.chart_builder import build_chart_spec
from app.services.duckdb_engine import DuckDBEngine

_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

_NON_ADDITIVE_TOKENS = (
    "pct",
    "percent",
    "percentage",
    "rate",
    "ratio",
    "margin",
    "score",
    "rating",
    "age",
    "year",
    "month",
    "day",
    "latitude",
    "longitude",
    "lat",
    "lng",
    "lon",
    "unit_price",
    "unit_cost",
    "price",
    "temperature",
    "index",
)
_ADDITIVE_PRIORITY_TOKENS = (
    "revenue",
    "sales",
    "profit",
    "amount",
    "cost",
    "spend",
    "salary",
    "payroll",
    "budget",
    "quantity",
    "units",
    "hours",
    "count",
    "total",
)
_CURRENCY_NAME_TOKENS = (
    "revenue",
    "sales",
    "profit",
    "cost",
    "price",
    "amount",
    "spend",
    "salary",
    "budget",
    "income",
)


def _is_identifier(col: ColumnSchema) -> bool:
    cname = col.column_name.lower()
    return (
        col.classification == "identifier"
        or cname == "id"
        or cname.endswith(("_id", "_key", "_code", "postal_code", "zip", "zip_code"))
    )


def _is_non_additive_measure(col: ColumnSchema) -> bool:
    cname = col.column_name.lower()
    return any(tok in cname for tok in _NON_ADDITIVE_TOKENS)


def _metric_priority_score(col: ColumnSchema) -> tuple[int, str]:
    cname = col.column_name.lower()
    for idx, tok in enumerate(_ADDITIVE_PRIORITY_TOKENS):
        if tok in cname:
            return (0 if not _is_non_additive_measure(col) else 2, f"{idx:02d}_{cname}")
    if _is_non_additive_measure(col):
        return (2, cname)
    return (1, cname)


def _format_num(val: Any, col_name: str = "") -> str:
    if val is None or isinstance(val, bool):
        return "—"
    fval = float(val)
    cname = col_name.lower()
    if any(tok in cname for tok in _CURRENCY_NAME_TOKENS) and "count" not in cname and "qty" not in cname:
        return f"-${abs(fval):,.2f}" if fval < 0 else f"${fval:,.2f}"
    if float(fval).is_integer() and abs(fval) >= 1:
        return f"{int(fval):,}"
    return f"{fval:,.2f}"


class DashboardService:
    """Builds and refreshes schema-aware KPI + chart dashboards for arbitrary session datasets."""

    def __init__(
        self,
        *,
        dataset_repo: DatasetRepository,
        dashboard_repo: DashboardRepository,
        conversation_repo: ConversationRepository,
        duckdb_engine: DuckDBEngine,
        settings: Settings,
    ) -> None:
        self._dataset_repo = dataset_repo
        self._dashboard_repo = dashboard_repo
        self._conv_repo = conversation_repo
        self._duckdb = duckdb_engine
        self._settings = settings

    def generate(self, session_id: str, req: DashboardGenerateRequest) -> DashboardResponse:
        records = self._select_records(session_id, req.dataset_ids)
        dashboard_id = generate_id("dash", 12)
        return self._build_and_persist(
            session_id=session_id,
            dashboard_id=dashboard_id,
            records=records,
            title=req.title,
            filters=req.filters,
            created_at=utc_now_iso(),
        )

    def refresh(
        self,
        session_id: str,
        dashboard_id: str,
        filters: DashboardFilterInput | None = None,
    ) -> DashboardResponse:
        existing = self._dashboard_repo.get(session_id, dashboard_id)
        if existing is None:
            raise AppError(
                status_code=404,
                code="DASHBOARD_NOT_FOUND",
                message=f"Dashboard '{dashboard_id}' was not found in this session.",
            )
        effective_filters = (
            filters if filters is not None else self._dashboard_repo.get_filters(session_id, dashboard_id)
        )
        records = self._select_records(session_id, existing.dataset_ids)
        return self._build_and_persist(
            session_id=session_id,
            dashboard_id=dashboard_id,
            records=records,
            title=existing.title,
            filters=effective_filters,
            created_at=existing.generated_at,
        )

    def _select_records(self, session_id: str, requested_ids: list[str] | None) -> list[DatasetRecord]:
        all_records = self._dataset_repo.list_by_session(session_id)
        if not all_records:
            raise AppError(
                status_code=400,
                code="NO_DATASETS_IN_SESSION",
                message="Upload at least one CSV dataset before generating an automatic dashboard.",
            )
        by_id = {r.id: r for r in all_records}
        if not requested_ids:
            return all_records
        missing = [did for did in requested_ids if did not in by_id]
        if missing:
            raise AppError(
                status_code=404,
                code="DATASET_NOT_FOUND",
                message=f"Dataset(s) not found in active session: {', '.join(missing)}.",
            )
        return [by_id[did] for did in requested_ids]

    def _validate_filters(
        self,
        *,
        primary_rec: DatasetRecord,
        columns: list[ColumnSchema],
        filters: DashboardFilterInput | None,
    ) -> tuple[str, list[str]]:
        """Validate filter fields against actual schema columns and return safe DuckDB WHERE clause."""
        if filters is None:
            return "", []
        if filters.dataset_id and filters.dataset_id != primary_rec.id:
            # Explicit target check handled on caller or scoped to matching dataset
            raise AppError(
                status_code=400,
                code="INVALID_DASHBOARD_FILTER",
                message="Filter dataset_id does not match primary dashboard dataset.",
            )

        col_map = {c.column_name: c for c in columns}
        clauses: list[str] = []
        applied: list[str] = []

        if filters.date_from or filters.date_to:
            date_col = filters.date_column or next(
                (c.column_name for c in columns if c.logical_type in ("date", "datetime")),
                None,
            )
            if not date_col or date_col not in col_map:
                raise AppError(
                    status_code=400,
                    code="INVALID_DASHBOARD_FILTER",
                    message="Date range filter requires a valid date or datetime column.",
                )
            col_meta = col_map[date_col]
            if col_meta.logical_type not in ("date", "datetime"):
                raise AppError(
                    status_code=400,
                    code="INVALID_DASHBOARD_FILTER",
                    message=f"Column '{date_col}' is not a date or datetime column.",
                )
            if filters.date_from:
                if not _ISO_DATE_RE.match(filters.date_from.strip()):
                    raise AppError(
                        status_code=400,
                        code="INVALID_DASHBOARD_FILTER",
                        message="Filter 'date_from' must use YYYY-MM-DD format.",
                    )
                val = filters.date_from.strip()
                clauses.append(f"CAST({date_col} AS DATE) >= DATE '{val}'")
                applied.append(f"{date_col} >= {val}")
            if filters.date_to:
                if not _ISO_DATE_RE.match(filters.date_to.strip()):
                    raise AppError(
                        status_code=400,
                        code="INVALID_DASHBOARD_FILTER",
                        message="Filter 'date_to' must use YYYY-MM-DD format.",
                    )
                val = filters.date_to.strip()
                clauses.append(f"CAST({date_col} AS DATE) <= DATE '{val}'")
                applied.append(f"{date_col} <= {val}")

        if filters.dimension_column and filters.dimension_value is not None and filters.dimension_value != "":
            dim_col = filters.dimension_column.strip()
            dim_meta = col_map.get(dim_col)
            if dim_meta is None:
                raise AppError(
                    status_code=400,
                    code="INVALID_DASHBOARD_FILTER",
                    message=(
                        f"Dimension column '{dim_col}' does not exist in dataset '{primary_rec.table_name}'."
                    ),
                )
            if dim_meta.logical_type not in ("string", "integer", "boolean"):
                raise AppError(
                    status_code=400,
                    code="INVALID_DASHBOARD_FILTER",
                    message=f"Dimension filtering is unsupported for column type '{dim_meta.logical_type}'.",
                )
            raw_val = filters.dimension_value.strip()[:120]
            if dim_meta.logical_type == "integer":
                try:
                    int_val = int(raw_val)
                except ValueError as exc:
                    raise AppError(
                        status_code=400,
                        code="INVALID_DASHBOARD_FILTER",
                        message=f"Expected integer filter value for column '{dim_col}'.",
                    ) from exc
                clauses.append(f"{dim_col} = {int_val}")
            else:
                escaped = raw_val.replace("'", "''")
                clauses.append(f"CAST({dim_col} AS VARCHAR) = '{escaped}'")
            applied.append(f"{dim_col} = {raw_val}")

        where_sql = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        return where_sql, applied

    def _collect_available_filters(
        self,
        record: DatasetRecord,
        columns: list[ColumnSchema],
        profile: DatasetProfileResponse,
    ) -> list[DashboardAvailableFilter]:
        prof_by_name = {c.column_name: c for c in profile.column_profiles}
        avail: list[DashboardAvailableFilter] = []
        for col in columns:
            cprof = prof_by_name.get(col.column_name)
            if col.logical_type in ("date", "datetime") and cprof is not None:
                tstats = cprof.temporal_stats
                avail.append(
                    DashboardAvailableFilter(
                        dataset_id=record.id,
                        table_name=record.table_name,
                        column_name=col.column_name,
                        filter_kind="date_range",
                        min_date=tstats.earliest[:10] if tstats and tstats.earliest else None,
                        max_date=tstats.latest[:10] if tstats and tstats.latest else None,
                    )
                )
            elif (
                col.classification == "categorical"
                and not _is_identifier(col)
                and col.unique_count >= 2
                and col.unique_count <= 25
                and cprof is not None
                and cprof.categorical_stats is not None
                and cprof.categorical_stats.top_categories
            ):
                avail.append(
                    DashboardAvailableFilter(
                        dataset_id=record.id,
                        table_name=record.table_name,
                        column_name=col.column_name,
                        filter_kind="category",
                        sample_values=[cat.value for cat in cprof.categorical_stats.top_categories[:15]],
                    )
                )
        return avail[:6]

    def _build_and_persist(
        self,
        *,
        session_id: str,
        dashboard_id: str,
        records: list[DatasetRecord],
        title: str | None,
        filters: DashboardFilterInput | None,
        created_at: str,
    ) -> DashboardResponse:
        now = utc_now_iso()
        primary = records[0]
        if filters and filters.dataset_id:
            match = next((r for r in records if r.id == filters.dataset_id), None)
            if match is not None:
                primary = match

        cols = self._dataset_repo.get_columns(session_id, primary.id)
        profile = self._dataset_repo.parse_profile(primary)
        where_sql, applied_filters = self._validate_filters(
            primary_rec=primary,
            columns=cols,
            filters=filters,
        )
        avail_filters = self._collect_available_filters(primary, cols, profile)

        # Classify columns dynamically
        id_cols = [c for c in cols if _is_identifier(c)]
        date_cols = [c for c in cols if c.logical_type in ("date", "datetime")]
        cat_cols = [
            c
            for c in cols
            if c.classification == "categorical" and not _is_identifier(c) and 2 <= c.unique_count <= 30
        ]
        if not cat_cols:
            cat_cols = [
                c
                for c in cols
                if c.logical_type == "string" and not _is_identifier(c) and 2 <= c.unique_count <= 30
            ]

        measure_cols = sorted(
            [c for c in cols if c.logical_type in ("integer", "float") and not _is_identifier(c)],
            key=_metric_priority_score,
        )
        additive_cols = [c for c in measure_cols if not _is_non_additive_measure(c)]
        primary_measure = additive_cols[0] if additive_cols else (measure_cols[0] if measure_cols else None)

        widgets: list[DashboardWidget] = []
        insights: list[str] = []
        warnings: list[str] = []
        query_budget = self._settings.max_dashboard_queries
        widget_budget = self._settings.max_dashboard_widgets
        queries_used = 0
        cache_hits = 0

        def _run_sql(sql: str):
            nonlocal queries_used, cache_hits
            if queries_used >= query_budget:
                return None
            queries_used += 1
            res = self._duckdb.execute_query(session_id, sql)
            if res.cache_hit:
                cache_hits += 1
            return res

        # 1. Core Summary KPI Query (Record Count, Entity Cardinality, Measure Aggregations)
        select_parts = ["COUNT(*) AS record_count"]
        primary_id_col = id_cols[0] if id_cols else (cat_cols[0] if cat_cols else None)
        if primary_id_col:
            select_parts.append(f"COUNT(DISTINCT {primary_id_col.column_name}) AS unique_entities")

        kpi_measures = measure_cols[:3]
        for m in kpi_measures:
            if not _is_non_additive_measure(m):
                select_parts.append(f"ROUND(SUM({m.column_name}), 2) AS sum_{m.column_name}")
            select_parts.append(f"ROUND(AVG({m.column_name}), 2) AS avg_{m.column_name}")
            select_parts.append(f"ROUND(MIN({m.column_name}), 2) AS min_{m.column_name}")
            select_parts.append(f"ROUND(MAX({m.column_name}), 2) AS max_{m.column_name}")

        summary_sql = f"SELECT {', '.join(select_parts)} FROM {primary.table_name}{where_sql}"
        summary_res = _run_sql(summary_sql)
        summary_row = summary_res.rows[0] if summary_res and summary_res.rows else {}
        filtered_rows = int(summary_row.get("record_count") or 0)

        if len(widgets) < widget_budget:
            widgets.append(
                DashboardWidget(
                    widget_id=generate_id("wid", 8),
                    title="Total Records",
                    widget_type="kpi",
                    dataset_ids=[primary.id],
                    table_names=[primary.table_name],
                    metric_definition=f"COUNT(*) rows in {primary.table_name}",
                    value=filtered_rows,
                    formatted_value=f"{filtered_rows:,}",
                    subtitle=f"{primary.column_count} columns • {', '.join(r.table_name for r in records)}",
                    validated_sql=summary_res.validated_sql if summary_res else None,
                    applied_filters=applied_filters,
                    methodology="Direct filtered SQL row count via read-only DuckDB.",
                    generated_at=now,
                )
            )

        if primary_id_col and len(widgets) < widget_budget:
            uniq_val = int(summary_row.get("unique_entities") or 0)
            widgets.append(
                DashboardWidget(
                    widget_id=generate_id("wid", 8),
                    title=f"Unique {primary_id_col.original_name}",
                    widget_type="kpi",
                    dataset_ids=[primary.id],
                    table_names=[primary.table_name],
                    metric_definition=f"COUNT(DISTINCT {primary_id_col.column_name})",
                    value=uniq_val,
                    formatted_value=f"{uniq_val:,}",
                    subtitle=f"Distinct values in {primary_id_col.column_name}",
                    validated_sql=summary_res.validated_sql if summary_res else None,
                    applied_filters=applied_filters,
                    methodology="Distinct entity count via DuckDB without summing identifier codes.",
                    generated_at=now,
                )
            )

        for m in kpi_measures[:2]:
            if len(widgets) >= widget_budget:
                break
            is_non_add = _is_non_additive_measure(m)
            key_name = f"avg_{m.column_name}" if is_non_add else f"sum_{m.column_name}"
            val = summary_row.get(key_name)
            avg_val = summary_row.get(f"avg_{m.column_name}")
            min_val = summary_row.get(f"min_{m.column_name}")
            max_val = summary_row.get(f"max_{m.column_name}")
            agg_label = "Mean" if is_non_add else "Total"
            widgets.append(
                DashboardWidget(
                    widget_id=generate_id("wid", 8),
                    title=f"{agg_label} {m.original_name}",
                    widget_type="kpi",
                    dataset_ids=[primary.id],
                    table_names=[primary.table_name],
                    metric_definition=(
                        f"AVG({m.column_name}) (non-additive measure not summed)"
                        if is_non_add
                        else f"SUM({m.column_name})"
                    ),
                    value=val,
                    formatted_value=_format_num(val, m.column_name),
                    subtitle=(
                        f"Avg {_format_num(avg_val, m.column_name)} • "
                        f"Min {_format_num(min_val, m.column_name)} / "
                        f"Max {_format_num(max_val, m.column_name)}"
                    ),
                    validated_sql=summary_res.validated_sql if summary_res else None,
                    applied_filters=applied_filters,
                    methodology=(
                        "Average/min/max computed on non-additive rate/price/score column."
                        if is_non_add
                        else "Validated cumulative sum and bounds computed across filtered rows."
                    ),
                    generated_at=now,
                )
            )

        # Missing percentage + overall quality KPI cards
        total_cells = max(1, sum(r.row_count * r.column_count for r in records))
        total_missing = sum(r.missing_value_count for r in records)
        missing_pct = round((total_missing / total_cells) * 100.0, 2)
        mean_quality = round(sum(r.quality_score for r in records) / len(records), 1)
        if len(widgets) < widget_budget:
            widgets.append(
                DashboardWidget(
                    widget_id=generate_id("wid", 8),
                    title="Missing Cell Rate",
                    widget_type="kpi",
                    dataset_ids=[r.id for r in records],
                    table_names=[r.table_name for r in records],
                    metric_definition="missing_value_count / (row_count * column_count) * 100",
                    value=missing_pct,
                    formatted_value=f"{missing_pct:.2f}%",
                    subtitle=f"{total_missing:,} missing cells • Mean Quality {mean_quality}/100",
                    applied_filters=[],
                    methodology="Computed from deterministic ingestion profiles across selected datasets.",
                    generated_at=now,
                )
            )

        if filtered_rows == 0:
            warnings.append("Applied filters matched 0 rows in the active dataset.")

        # 2. Temporal Trend Chart Widget (if valid date/datetime column + measure exist)
        if date_cols and primary_measure and filtered_rows > 0 and len(widgets) < widget_budget:
            dcol = date_cols[0]
            agg_fn = "AVG" if _is_non_additive_measure(primary_measure) else "SUM"
            alias = f"{'avg' if agg_fn == 'AVG' else 'total'}_{primary_measure.column_name}"
            trend_sql = (
                f"SELECT STRFTIME({dcol.column_name}, '%Y-%m') AS period, "
                f"ROUND({agg_fn}({primary_measure.column_name}), 2) AS {alias}, "
                f"COUNT(*) AS records "
                f"FROM {primary.table_name}{where_sql} "
                f"GROUP BY 1 ORDER BY 1"
            )
            t_res = _run_sql(trend_sql)
            if t_res and len(t_res.rows) >= 2:
                chart = build_chart_spec(
                    chart_type="line",
                    columns=t_res.columns,
                    rows=t_res.rows,
                    title=f"{primary_measure.original_name} Trend Over {dcol.original_name}",
                    x_column="period",
                    y_column=alias,
                )
                peak = max(t_res.rows, key=lambda r: float(r.get(alias) or 0))
                trough = min(t_res.rows, key=lambda r: float(r.get(alias) or 0))
                insights.append(
                    f"Temporal {primary_measure.original_name} ({agg_fn}) peaked in {peak['period']} "
                    f"({_format_num(peak[alias], primary_measure.column_name)}) and reached its lowest point "
                    f"in {trough['period']} ({_format_num(trough[alias], primary_measure.column_name)})."
                )
                widgets.append(
                    DashboardWidget(
                        widget_id=generate_id("wid", 8),
                        title=chart.title,
                        widget_type="chart",
                        dataset_ids=[primary.id],
                        table_names=[primary.table_name],
                        metric_definition=f"{agg_fn}({primary_measure.column_name}) by month",
                        chart=chart,
                        rows=t_res.rows,
                        columns=t_res.columns,
                        validated_sql=t_res.validated_sql,
                        applied_filters=applied_filters,
                        methodology=f"Chronological monthly aggregation over {dcol.column_name}.",
                        generated_at=now,
                    )
                )

        # 3. Category Breakdown Chart Widget (top & bottom categories)
        if cat_cols and primary_measure and filtered_rows > 0 and len(widgets) < widget_budget:
            ccol = cat_cols[0]
            agg_fn = "AVG" if _is_non_additive_measure(primary_measure) else "SUM"
            alias = f"{'avg' if agg_fn == 'AVG' else 'total'}_{primary_measure.column_name}"
            cat_sql = (
                f"SELECT {ccol.column_name}, "
                f"ROUND({agg_fn}({primary_measure.column_name}), 2) AS {alias}, "
                f"COUNT(*) AS records "
                f"FROM {primary.table_name}{where_sql} "
                f"GROUP BY {ccol.column_name} ORDER BY {alias} DESC LIMIT 10"
            )
            c_res = _run_sql(cat_sql)
            if c_res and len(c_res.rows) >= 1:
                chart = build_chart_spec(
                    chart_type="bar",
                    columns=c_res.columns,
                    rows=c_res.rows,
                    title=f"{primary_measure.original_name} by {ccol.original_name}",
                    x_column=ccol.column_name,
                    y_column=alias,
                )
                top_row = c_res.rows[0]
                bot_row = c_res.rows[-1]
                insights.append(
                    f"Across {ccol.original_name}, '{top_row[ccol.column_name]}' ranks highest "
                    f"({_format_num(top_row[alias], primary_measure.column_name)}) while "
                    f"'{bot_row[ccol.column_name]}' is lowest "
                    f"({_format_num(bot_row[alias], primary_measure.column_name)})."
                )
                widgets.append(
                    DashboardWidget(
                        widget_id=generate_id("wid", 8),
                        title=chart.title,
                        widget_type="chart",
                        dataset_ids=[primary.id],
                        table_names=[primary.table_name],
                        metric_definition=(f"{agg_fn}({primary_measure.column_name}) by {ccol.column_name}"),
                        chart=chart,
                        rows=c_res.rows,
                        columns=c_res.columns,
                        validated_sql=c_res.validated_sql,
                        applied_filters=applied_filters,
                        methodology=(
                            f"Top categories ordered descending by {agg_fn}({primary_measure.column_name})."
                        ),
                        generated_at=now,
                    )
                )
        elif cat_cols and filtered_rows > 0 and len(widgets) < widget_budget:
            # Categorical-only dataset fallback: frequency breakdown
            ccol = cat_cols[0]
            freq_sql = (
                f"SELECT {ccol.column_name}, COUNT(*) AS record_count "
                f"FROM {primary.table_name}{where_sql} "
                f"GROUP BY {ccol.column_name} ORDER BY record_count DESC LIMIT 10"
            )
            f_res = _run_sql(freq_sql)
            if f_res and f_res.rows:
                chart = build_chart_spec(
                    chart_type="bar",
                    columns=f_res.columns,
                    rows=f_res.rows,
                    title=f"Record Distribution by {ccol.original_name}",
                    x_column=ccol.column_name,
                    y_column="record_count",
                )
                widgets.append(
                    DashboardWidget(
                        widget_id=generate_id("wid", 8),
                        title=chart.title,
                        widget_type="chart",
                        dataset_ids=[primary.id],
                        table_names=[primary.table_name],
                        metric_definition=f"COUNT(*) by {ccol.column_name}",
                        chart=chart,
                        rows=f_res.rows,
                        columns=f_res.columns,
                        validated_sql=f_res.validated_sql,
                        applied_filters=applied_filters,
                        methodology="Record frequency count for non-numeric categorical dimension.",
                        generated_at=now,
                    )
                )

        # 4. Numeric Distribution Widget
        if primary_measure and filtered_rows >= 5 and len(widgets) < widget_budget:
            dist_sql = f"SELECT {primary_measure.column_name} FROM {primary.table_name}{where_sql} LIMIT 250"
            d_res = _run_sql(dist_sql)
            if d_res and len(d_res.rows) >= 5:
                try:
                    chart = build_chart_spec(
                        chart_type="histogram",
                        columns=d_res.columns,
                        rows=d_res.rows,
                        title=f"Distribution of {primary_measure.original_name}",
                        x_column=primary_measure.column_name,
                    )
                    widgets.append(
                        DashboardWidget(
                            widget_id=generate_id("wid", 8),
                            title=chart.title,
                            widget_type="chart",
                            dataset_ids=[primary.id],
                            table_names=[primary.table_name],
                            metric_definition=f"Value distribution of {primary_measure.column_name}",
                            chart=chart,
                            validated_sql=d_res.validated_sql,
                            applied_filters=applied_filters,
                            methodology=(
                                "Bounded sample distribution (up to 250 rows) plotted as histogram."
                            ),
                            generated_at=now,
                        )
                    )
                except AppError:
                    pass

        # 5. Correlation Scatter Widget (when >= 2 distinct numeric measures exist)
        if len(measure_cols) >= 2 and filtered_rows >= 5 and len(widgets) < widget_budget:
            x_col, y_col = measure_cols[0], measure_cols[1]
            corr_sql = (
                f"SELECT {x_col.column_name}, {y_col.column_name} "
                f"FROM {primary.table_name}{where_sql} "
                f"LIMIT 250"
            )
            s_res = _run_sql(corr_sql)
            if s_res and len(s_res.rows) >= 5:
                try:
                    pairs = [
                        (float(r[x_col.column_name]), float(r[y_col.column_name]))
                        for r in s_res.rows
                        if isinstance(r.get(x_col.column_name), (int, float))
                        and isinstance(r.get(y_col.column_name), (int, float))
                    ]
                    r_val = _pearson_correlation(pairs)
                    corr_note = (
                        f"Pearson r={r_val:.3f} across {len(pairs)} pairs "
                        "(correlation does not establish causation)."
                        if r_val is not None
                        else "Scatter pairs plotted directly from filtered rows."
                    )
                    chart = build_chart_spec(
                        chart_type="scatter",
                        columns=s_res.columns,
                        rows=s_res.rows,
                        title=f"{x_col.original_name} vs {y_col.original_name}",
                        x_column=x_col.column_name,
                        y_column=y_col.column_name,
                        subtitle=corr_note,
                    )
                    if r_val is not None and abs(r_val) >= 0.4:
                        insights.append(
                            f"Observed statistical association between {x_col.original_name} and "
                            f"{y_col.original_name} (Pearson r={r_val:.2f}; "
                            "correlation does not imply causation)."
                        )
                    widgets.append(
                        DashboardWidget(
                            widget_id=generate_id("wid", 8),
                            title=chart.title,
                            widget_type="chart",
                            dataset_ids=[primary.id],
                            table_names=[primary.table_name],
                            metric_definition=(
                                f"Scatter correlation: {x_col.column_name} vs {y_col.column_name}"
                            ),
                            chart=chart,
                            validated_sql=s_res.validated_sql,
                            applied_filters=applied_filters,
                            methodology=corr_note,
                            generated_at=now,
                        )
                    )
                except AppError:
                    pass

        if not insights:
            insights.append(
                f"Dataset '{primary.original_filename}' contains {filtered_rows:,} active record(s) across "
                f"{primary.column_count} column(s) with quality score {primary.quality_score:.1f}/100."
            )

        fingerprint = hashlib.sha256(
            ",".join(f"{r.id}:{r.sha256}" for r in records).encode("utf-8")
        ).hexdigest()
        resolved_title = title or f"{primary.table_name.replace('_', ' ').title()} Executive Dashboard"
        dashboard = DashboardResponse(
            dashboard_id=dashboard_id,
            session_id=session_id,
            title=resolved_title,
            dataset_ids=[r.id for r in records],
            table_names=[r.table_name for r in records],
            applied_filters=applied_filters,
            available_filters=avail_filters,
            widgets=widgets[:widget_budget],
            insights=insights,
            warnings=warnings,
            invalidated=False,
            generated_at=created_at,
            updated_at=now,
            query_count=queries_used,
            cache_hits=cache_hits,
        )
        return self._dashboard_repo.save(
            dashboard=dashboard,
            fingerprint=fingerprint,
            filters=filters,
        )


def _pearson_correlation(pairs: list[tuple[float, float]]) -> float | None:
    if len(pairs) < 3:
        return None
    xs = [p[0] for p in pairs]
    ys = [p[1] for p in pairs]
    mx = sum(xs) / len(xs)
    my = sum(ys) / len(ys)
    num = sum((x - mx) * (y - my) for x, y in pairs)
    den_x = sum((x - mx) ** 2 for x in xs)
    den_y = sum((y - my) ** 2 for y in ys)
    if den_x <= 0 or den_y <= 0:
        return None
    r = num / math.sqrt(den_x * den_y)
    return max(-1.0, min(1.0, r)) if math.isfinite(r) else None
