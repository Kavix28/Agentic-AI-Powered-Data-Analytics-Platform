"""Schema-aware business metric resolution and SQL semantic alignment checks."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp

from app.schemas.dataset import ColumnSchema, DatasetSummary
from app.schemas.relationship import RelationshipSchema

_PROFIT_TOKENS = (
    "net_profit",
    "profit",
    "net_income",
    "operating_profit",
    "gross_profit",
    "earnings",
    "ebitda",
    "surplus",
)
_REVENUE_TOKENS = (
    "total_revenue",
    "revenue",
    "total_sales",
    "net_sales",
    "gross_sales",
    "sales_amount",
    "sales",
    "turnover",
    "billing",
    "income",
    "amount",
)
_COST_TOKENS = (
    "total_cost",
    "cost",
    "cogs",
    "expense",
    "expenses",
    "spend",
    "unit_cost",
)
_MARGIN_TOKENS = ("profit_margin", "gross_margin", "margin", "margin_pct")
_QTY_TOKENS = ("quantity", "qty", "units_sold", "units", "volume")

_ENTITY_NOUNS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("product", ("product", "item", "sku", "merchandise", "goods", "offering", "service", "course")),
    ("customer", ("customer", "client", "buyer", "account", "member", "subscriber")),
    ("region", ("region", "territory", "zone", "country", "state", "city", "market", "location", "area")),
    ("category", ("category", "segment", "department", "division", "team", "channel", "brand")),
    ("employee", ("employee", "staff", "rep", "agent", "associate", "worker")),
)

_UNDERPERFORM_RE = re.compile(
    r"\b(underperform(?:ing|ance)?|poorly|poor\s+perform\w*|losing|loss[- ]?making|"
    r"unprofitable|weakest|worst[- ]?performing)\b",
    re.IGNORECASE,
)
_EXPLICIT_REVENUE_RE = re.compile(
    r"\b(?:by|based\s+on|using|terms\s+of|lowest|bottom)\s+(?:total\s+)?(?:revenue|sales|turnover|billing)\b|"
    r"\brevenue\s+(?:under|below|less\s+than)\b",
    re.IGNORECASE,
)
_EXPLICIT_MARGIN_RE = re.compile(r"\b(?:profit\s+)?margin\b", re.IGNORECASE)
_EXPLICIT_GROWTH_RE = re.compile(
    r"\b(?:growth|mom|month[- ]over[- ]month|yoy|declin(?:e|ing))\b", re.IGNORECASE
)
_EXPLICIT_PROFIT_RE = re.compile(r"\b(?:net\s+)?(?:profit|loss|income|earnings)\b", re.IGNORECASE)
_SCORE_TOKENS = ("score", "rating", "kpi", "performance", "efficiency")


@dataclass(frozen=True, slots=True)
class MetricCandidate:
    """Resolved column candidate backing a semantic metric."""

    table_name: str
    dataset_id: str
    column_name: str
    concept: str


@dataclass(frozen=True, slots=True)
class MetricResolution:
    """Structured business metric resolution injected into planner & SQL stages."""

    concept: str
    explicit_user_metric: bool
    metric_label: str
    primary_columns: list[str] = field(default_factory=list)
    required_sql_columns: list[str] = field(default_factory=list)
    derived_profit: tuple[str, str] | None = None
    entity_columns: list[str] = field(default_factory=list)
    recommended_dataset_ids: list[str] = field(default_factory=list)
    sql_guidance: str = ""
    definition_disclosure: str = ""
    requires_profit_alignment: bool = False
    requires_negative_or_asc: bool = False
    needs_clarification: bool = False
    clarification_question: str | None = None

    def to_prompt_dict(self) -> dict[str, object]:
        return {
            "concept": self.concept,
            "explicit_user_metric": self.explicit_user_metric,
            "metric_label": self.metric_label,
            "primary_columns": self.primary_columns,
            "derived_profit": list(self.derived_profit) if self.derived_profit else None,
            "entity_columns": self.entity_columns,
            "recommended_dataset_ids": self.recommended_dataset_ids,
            "sql_guidance": self.sql_guidance,
            "definition_disclosure": self.definition_disclosure,
        }


def _match_numeric_column(
    datasets: list[DatasetSummary],
    tokens: tuple[str, ...],
    concept: str,
) -> MetricCandidate | None:
    """Find best numeric non-identifier column matching ordered semantic tokens."""
    best_score = -1
    best: MetricCandidate | None = None
    for ds in datasets:
        for col in ds.columns:
            if col.logical_type not in ("integer", "float") or col.classification == "identifier":
                continue
            cname = col.column_name.lower()
            oname = col.original_name.lower()
            for rank, tok in enumerate(tokens):
                score = -1
                if cname == tok or oname == tok:
                    score = 100 - rank
                elif tok in cname or tok in oname:
                    # Penalize unit_price/unit_cost when additive aggregate columns exist
                    penalty = 15 if cname.startswith("unit_") else 0
                    score = (70 - rank) - penalty
                if score > best_score:
                    best_score = score
                    best = MetricCandidate(
                        table_name=ds.table_name,
                        dataset_id=ds.dataset_id,
                        column_name=col.column_name,
                        concept=concept,
                    )
    return best if best_score > 0 else None


def _match_explicit_column_in_question(
    question_lower: str,
    datasets: list[DatasetSummary],
) -> MetricCandidate | None:
    """Check if user literally named a numeric column in the question."""
    for ds in datasets:
        for col in ds.columns:
            if col.logical_type not in ("integer", "float"):
                continue
            variants = {
                col.column_name.lower(),
                col.column_name.lower().replace("_", " "),
                col.original_name.lower(),
            }
            if any(v and re.search(rf"\b{re.escape(v)}\b", question_lower) for v in variants):
                return MetricCandidate(
                    table_name=ds.table_name,
                    dataset_id=ds.dataset_id,
                    column_name=col.column_name,
                    concept="explicit_column",
                )
    return None


def _find_entity_columns(
    question_lower: str,
    datasets: list[DatasetSummary],
    relationships: list[RelationshipSchema],
    preferred_table: str | None = None,
) -> tuple[list[str], list[str]]:
    """Resolve grouping entity columns and dataset IDs based on question entity nouns."""
    requested_family: tuple[str, ...] = ()
    for _, synonyms in _ENTITY_NOUNS:
        if any(re.search(rf"\b{re.escape(w)}s?\b", question_lower) for w in synonyms):
            requested_family = synonyms
            break

    if not requested_family:
        return [], []

    id_col: tuple[str, str, str] | None = None  # (dataset_id, table, col)
    name_col: tuple[str, str, str] | None = None

    def _matches_family(col: ColumnSchema) -> int:
        cname = col.column_name.lower()
        oname = col.original_name.lower()
        for syn in requested_family:
            if cname == syn or cname == f"{syn}_name" or cname == f"{syn}_title":
                return 3
            if cname == f"{syn}_id" or cname == f"{syn}_code" or cname == f"{syn}_key":
                return 2
            if syn in cname or syn in oname:
                return 1
        return 0

    for ds in datasets:
        for col in ds.columns:
            score = _matches_family(col)
            if score == 0:
                continue
            cname = col.column_name.lower()
            is_label = any(s in cname for s in ("_name", "_title", "label")) or (
                col.classification != "identifier" and col.logical_type == "string"
            )
            if col.classification == "identifier" or cname.endswith(("_id", "_code", "_key")):
                if id_col is None or ds.table_name == preferred_table:
                    id_col = (ds.dataset_id, ds.table_name, col.column_name)
            elif is_label and (name_col is None or score >= 3):
                name_col = (ds.dataset_id, ds.table_name, col.column_name)

    chosen_cols: list[str] = []
    chosen_ds_ids: list[str] = []
    if id_col:
        chosen_cols.append(id_col[2])
        chosen_ds_ids.append(id_col[0])
    if (
        name_col
        and name_col[2] not in chosen_cols
        and (not id_col or name_col[0] == id_col[0] or _has_safe_join(id_col[1], name_col[1], relationships))
    ):
        chosen_cols.append(name_col[2])
        if name_col[0] not in chosen_ds_ids:
            chosen_ds_ids.append(name_col[0])

    return chosen_cols, chosen_ds_ids


def _has_safe_join(left_table: str, right_table: str, relationships: list[RelationshipSchema]) -> bool:
    for r in relationships:
        pair = {r.left_table, r.right_table}
        if pair == {left_table, right_table} and (r.confirmed or r.cardinality != "many_to_many"):
            return True
    return False


def _has_date_column(datasets: list[DatasetSummary]) -> str | None:
    for ds in datasets:
        for col in ds.columns:
            if col.logical_type in ("date", "datetime"):
                return col.column_name
    return None


class MetricResolver:
    """Resolves business metrics and concepts dynamically from uploaded dataset schemas."""

    def resolve(
        self,
        *,
        question: str,
        datasets: list[DatasetSummary],
        relationships: list[RelationshipSchema],
    ) -> MetricResolution:
        q = question.strip().lower()
        profit_col = _match_numeric_column(datasets, _PROFIT_TOKENS, "profit")
        revenue_col = _match_numeric_column(datasets, _REVENUE_TOKENS, "revenue")
        cost_col = _match_numeric_column(datasets, _COST_TOKENS, "cost")
        margin_col = _match_numeric_column(datasets, _MARGIN_TOKENS, "profit_margin")
        score_col = _match_numeric_column(datasets, _SCORE_TOKENS, "score")
        explicit_col = _match_explicit_column_in_question(q, datasets)
        date_col = _has_date_column(datasets)

        is_underperforming = bool(_UNDERPERFORM_RE.search(q))
        wants_revenue = bool(_EXPLICIT_REVENUE_RE.search(q))
        wants_margin = bool(_EXPLICIT_MARGIN_RE.search(q))
        wants_growth = bool(_EXPLICIT_GROWTH_RE.search(q))
        wants_profit = bool(_EXPLICIT_PROFIT_RE.search(q))

        preferred_tbl = (
            profit_col.table_name
            if profit_col
            else (revenue_col.table_name if revenue_col else (datasets[0].table_name if datasets else None))
        )
        entity_cols, entity_ds_ids = _find_entity_columns(q, datasets, relationships, preferred_tbl)

        def _combine_ds(*extra_ds: MetricCandidate | None) -> list[str]:
            seen: list[str] = []
            for cand in extra_ds:
                if cand and cand.dataset_id not in seen:
                    seen.append(cand.dataset_id)
            for did in entity_ds_ids:
                if did not in seen:
                    seen.append(did)
            return seen or ([datasets[0].dataset_id] if datasets else [])

        # 1. Underperformance resolution
        if is_underperforming:
            if wants_revenue and revenue_col:
                return MetricResolution(
                    concept="underperformance",
                    explicit_user_metric=True,
                    metric_label=f"lowest aggregate {revenue_col.column_name}",
                    primary_columns=[revenue_col.column_name],
                    required_sql_columns=[revenue_col.column_name],
                    entity_columns=entity_cols,
                    recommended_dataset_ids=_combine_ds(revenue_col),
                    sql_guidance=(
                        f"Evaluate underperformance explicitly requested by user using lowest cumulative "
                        f"{revenue_col.table_name}.{revenue_col.column_name} (SUM ascending)."
                    ),
                    definition_disclosure=(
                        f"Evaluated underperformance by lowest cumulative {revenue_col.column_name} "
                        "per your explicit metric selection."
                    ),
                    requires_negative_or_asc=True,
                )

            if wants_margin and (margin_col or (profit_col and revenue_col)):
                req_cols = (
                    [margin_col.column_name]
                    if margin_col
                    else [profit_col.column_name, revenue_col.column_name]
                )  # type: ignore[union-attr]
                expr_hint = (
                    f"AVG({margin_col.column_name})"
                    if margin_col
                    else (
                        f"ROUND(SUM({profit_col.column_name}) / "  # type: ignore[union-attr]
                        f"NULLIF(SUM({revenue_col.column_name}), 0) * 100, 2)"
                    )
                )
                return MetricResolution(
                    concept="underperformance",
                    explicit_user_metric=True,
                    metric_label="lowest profit margin",
                    primary_columns=req_cols,
                    required_sql_columns=req_cols,
                    entity_columns=entity_cols,
                    recommended_dataset_ids=_combine_ds(margin_col or profit_col, revenue_col),
                    sql_guidance=f"Rank entities by lowest margin ascending using {expr_hint}.",
                    definition_disclosure=(
                        "Evaluated underperformance by lowest aggregate profit margin per request."
                    ),
                    requires_negative_or_asc=True,
                )

            if wants_growth:
                if not date_col:
                    return MetricResolution(
                        concept="growth",
                        explicit_user_metric=True,
                        metric_label="growth decline",
                        needs_clarification=True,
                        clarification_question=(
                            "No date or timestamp column exists for period-over-period growth. "
                            "Which metric column should define underperformance instead?"
                        ),
                    )
                metric = profit_col or revenue_col or explicit_col
                if metric:
                    return MetricResolution(
                        concept="growth",
                        explicit_user_metric=True,
                        metric_label=f"period decline in {metric.column_name}",
                        primary_columns=[metric.column_name, date_col],
                        required_sql_columns=[metric.column_name],
                        entity_columns=entity_cols,
                        recommended_dataset_ids=_combine_ds(metric),
                        sql_guidance=(
                            f"Aggregate {metric.column_name} by STRFTIME({date_col}, '%Y-%m') "
                            "and entity to identify declining periods."
                        ),
                        definition_disclosure=(
                            f"Evaluated declining period-over-period {metric.column_name} across {date_col}."
                        ),
                    )

            # Default underperformance preference: aggregate profit < 0 when profit column exists
            if profit_col:
                metric_alias = (
                    f"total_{profit_col.column_name}"
                    if profit_col.column_name != "profit"
                    else "total_profit"
                )
                group_hint = ", ".join(entity_cols) if entity_cols else "entity"
                return MetricResolution(
                    concept="underperformance",
                    explicit_user_metric=wants_profit,
                    metric_label=f"negative aggregate profit (SUM({profit_col.column_name}) < 0)",
                    primary_columns=[profit_col.column_name],
                    required_sql_columns=[profit_col.column_name],
                    entity_columns=entity_cols,
                    recommended_dataset_ids=_combine_ds(profit_col),
                    sql_guidance=(
                        "Define underperformance as negative cumulative profit: "
                        f"select grouping columns ({group_hint}), "
                        f"ROUND(SUM({profit_col.column_name}), 2) AS {metric_alias}"
                        + (
                            f", ROUND(SUM({revenue_col.column_name}), 2) AS total_revenue"
                            if revenue_col
                            else ""
                        )
                        + f" GROUP BY {group_hint} "
                        f"HAVING ROUND(SUM({profit_col.column_name}), 2) < 0 "
                        f"ORDER BY {metric_alias} ASC."
                    ),
                    definition_disclosure=(
                        f"Underperformance is defined as negative cumulative net profit "
                        f"(SUM({profit_col.column_name}) < 0), ordered from largest loss upward."
                    ),
                    requires_profit_alignment=True,
                    requires_negative_or_asc=True,
                )

            # Derivable profit = revenue - cost on same table
            if revenue_col and cost_col and revenue_col.dataset_id == cost_col.dataset_id:
                group_hint = ", ".join(entity_cols) if entity_cols else "entity"
                rev_c, cost_c = revenue_col.column_name, cost_col.column_name
                return MetricResolution(
                    concept="underperformance",
                    explicit_user_metric=False,
                    metric_label="negative derived profit (SUM(revenue - cost) < 0)",
                    primary_columns=[rev_c, cost_c],
                    required_sql_columns=[rev_c, cost_c],
                    derived_profit=(rev_c, cost_c),
                    entity_columns=entity_cols,
                    recommended_dataset_ids=_combine_ds(revenue_col, cost_col),
                    sql_guidance=(
                        "No explicit profit column exists, so derive cumulative profit as "
                        f"ROUND(SUM({rev_c}) - SUM({cost_c}), 2) AS derived_profit "
                        f"GROUP BY {group_hint} "
                        f"HAVING ROUND(SUM({rev_c}) - SUM({cost_c}), 2) < 0 "
                        "ORDER BY derived_profit ASC."
                    ),
                    definition_disclosure=(
                        "No direct profit column was found; defined underperformance as "
                        f"negative derived profit (SUM({rev_c}) - SUM({cost_c}) < 0)."
                    ),
                    requires_profit_alignment=True,
                    requires_negative_or_asc=True,
                )

            # Explicit or non-profit numeric metric fallback if a clear score/revenue measure exists
            fallback_cand = explicit_col or score_col or revenue_col
            if fallback_cand:
                group_hint = ", ".join(entity_cols) if entity_cols else "entity"
                return MetricResolution(
                    concept="underperformance",
                    explicit_user_metric=explicit_col is not None,
                    metric_label=f"lowest aggregate {fallback_cand.column_name}",
                    primary_columns=[fallback_cand.column_name],
                    required_sql_columns=[fallback_cand.column_name],
                    entity_columns=entity_cols,
                    recommended_dataset_ids=_combine_ds(fallback_cand),
                    sql_guidance=(
                        "No profit column exists on uploaded datasets; evaluate lowest "
                        f"performance using ROUND(SUM({fallback_cand.column_name}), 2) ordered ASC."
                    ),
                    definition_disclosure=(
                        f"No profit or cost columns exist in schema; evaluated underperformance "
                        f"using lowest {fallback_cand.column_name}."
                    ),
                    requires_negative_or_asc=True,
                )

            numeric_names = [
                f"{ds.table_name}.{c.column_name}"
                for ds in datasets
                for c in ds.columns
                if c.logical_type in ("integer", "float") and c.classification != "identifier"
            ]
            avail_hint = ", ".join(numeric_names[:8]) or "none available"
            return MetricResolution(
                concept="underperformance",
                explicit_user_metric=False,
                metric_label="unresolved",
                needs_clarification=True,
                clarification_question=(
                    "Uploaded dataset(s) lack a profit, revenue, or performance column to "
                    f"define 'underperformance'. Available numeric columns: {avail_hint}. "
                    "Which column should define underperformance?"
                ),
            )

        # 2. General business concept mapping
        if wants_margin and (margin_col or (profit_col and revenue_col)):
            cols = (
                [margin_col.column_name] if margin_col else [profit_col.column_name, revenue_col.column_name]
            )  # type: ignore[union-attr]
            return MetricResolution(
                concept="profit_margin",
                explicit_user_metric=True,
                metric_label="profit margin (%)",
                primary_columns=cols,
                required_sql_columns=cols,
                entity_columns=entity_cols,
                recommended_dataset_ids=_combine_ds(margin_col or profit_col, revenue_col),
                definition_disclosure="Computed profit margin ratio using profit relative to revenue.",
            )

        if wants_profit and profit_col:
            return MetricResolution(
                concept="profit",
                explicit_user_metric=True,
                metric_label=f"cumulative {profit_col.column_name}",
                primary_columns=[profit_col.column_name],
                required_sql_columns=[profit_col.column_name],
                entity_columns=entity_cols,
                recommended_dataset_ids=_combine_ds(profit_col),
                definition_disclosure=(
                    f"Evaluated profit using {profit_col.table_name}.{profit_col.column_name}."
                ),
            )

        if ("customer" in q and revenue_col) or ("regional" in q or "region" in q and revenue_col):
            concept = "customer_value" if "customer" in q else "regional_performance"
            return MetricResolution(
                concept=concept,
                explicit_user_metric=True,
                metric_label=f"total {revenue_col.column_name}",
                primary_columns=[revenue_col.column_name],
                required_sql_columns=[revenue_col.column_name],
                entity_columns=entity_cols,
                recommended_dataset_ids=_combine_ds(revenue_col),
                definition_disclosure=(
                    f"Measured {concept.replace('_', ' ')} via total {revenue_col.column_name}."
                ),
            )

        if explicit_col:
            return MetricResolution(
                concept="explicit_metric",
                explicit_user_metric=True,
                metric_label=explicit_col.column_name,
                primary_columns=[explicit_col.column_name],
                required_sql_columns=[explicit_col.column_name],
                entity_columns=entity_cols,
                recommended_dataset_ids=_combine_ds(explicit_col),
            )

        if revenue_col:
            return MetricResolution(
                concept="revenue",
                explicit_user_metric=False,
                metric_label=revenue_col.column_name,
                primary_columns=[revenue_col.column_name],
                required_sql_columns=[revenue_col.column_name],
                entity_columns=entity_cols,
                recommended_dataset_ids=_combine_ds(revenue_col),
            )

        return MetricResolution(
            concept="general",
            explicit_user_metric=False,
            metric_label="dataset metrics",
            entity_columns=entity_cols,
            recommended_dataset_ids=entity_ds_ids,
        )


def validate_sql_metric_alignment(sql: str, resolution: MetricResolution) -> str | None:
    """Verify via SQLGlot AST that generated SQL aligns with resolved required business metric."""
    if not resolution.requires_profit_alignment or not resolution.required_sql_columns:
        return None
    try:
        tree = sqlglot.parse_one(sql, read="duckdb")
    except Exception:
        return None

    col_refs = {col.name.lower() for col in tree.find_all(exp.Column)}
    missing = [req.lower() for req in resolution.required_sql_columns if req.lower() not in col_refs]
    if missing:
        expected = ", ".join(resolution.required_sql_columns)
        return (
            f"Metric alignment check failed: underperformance resolved to '{resolution.metric_label}', "
            f"requiring column(s) [{expected}] rather than substituting revenue or unrelated metrics. "
            f"Rewrite the query using {resolution.sql_guidance}"
        )

    # Check if negative filter (< 0) OR ascending ORDER BY is present so we do not return top performers
    if resolution.requires_negative_or_asc:
        has_lt_zero = any(isinstance(node, (exp.LT, exp.LTE)) for node in tree.find_all((exp.LT, exp.LTE)))
        has_asc_order = False
        order_node = tree.find(exp.Order)
        if order_node is not None:
            for ordered in order_node.expressions:
                if isinstance(ordered, exp.Ordered) and not ordered.args.get("desc"):
                    has_asc_order = True
        if not has_lt_zero and not has_asc_order:
            return (
                "Metric alignment check failed: underperformance SQL must either filter "
                "negative aggregate profit (HAVING ROUND(SUM(...), 2) < 0) or sort ASC."
            )

    return None
