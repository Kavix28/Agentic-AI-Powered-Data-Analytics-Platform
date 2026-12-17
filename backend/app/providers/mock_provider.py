"""Deterministic MockLLMProvider for automated testing and explicit demo mode."""

from __future__ import annotations

import json
import re
from typing import Any, TypeVar

from pydantic import BaseModel

from app.providers.base import BaseLLMProvider, LLMResponse, TokenUsage
from app.schemas.chat import AnalyticalPlan, GroundedNarrativeOutput, SQLGenerationOutput

T = TypeVar("T", bound=BaseModel)


def _extract_tag_json(text: str, tag: str) -> dict[str, Any]:
    match = re.search(rf"<{tag}>\s*(.*?)\s*</{tag}>", text, flags=re.DOTALL)
    if not match:
        return {}
    try:
        return json.loads(match.group(1))
    except Exception:
        return {}


def _extract_tag_text(text: str, tag: str) -> str:
    match = re.search(rf"<{tag}>\s*(.*?)\s*</{tag}>", text, flags=re.DOTALL)
    return match.group(1).strip() if match else ""


class MockLLMProvider(BaseLLMProvider):
    """Deterministic local test provider (never fabricates unobserved analytical results)."""

    provider_name = "mock"

    def __init__(
        self,
        *,
        model: str = "deterministic-mock",
        scripted_structured: list[BaseModel | Exception] | None = None,
        scripted_text: list[str | Exception] | None = None,
        max_retries: int = 2,
    ) -> None:
        super().__init__(model=model, timeout_seconds=10, max_retries=max_retries, max_output_tokens=2048)
        self._scripted_structured = list(scripted_structured or [])
        self._scripted_text = list(scripted_text or [])

    def check_availability(self) -> tuple[bool, str | None]:
        return True, None

    def _generate_text_once(self, *, system_prompt: str, user_prompt: str) -> LLMResponse[BaseModel]:
        if self._scripted_text:
            nxt = self._scripted_text.pop(0)
            if isinstance(nxt, Exception):
                raise nxt
            return LLMResponse(text=nxt, usage=TokenUsage(12, 12, 24))
        return LLMResponse(
            text="Deterministic mock response generated from verified analytical outputs.",
            usage=TokenUsage(10, 10, 20),
        )

    def _generate_structured_once(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema: type[T],
    ) -> LLMResponse[T]:
        if self._scripted_structured:
            nxt = self._scripted_structured.pop(0)
            if isinstance(nxt, Exception):
                raise nxt
            raw = nxt.model_dump_json()
            parsed = schema.model_validate_json(raw)
            return LLMResponse(text=raw, parsed=parsed, usage=TokenUsage(20, 20, 40))

        if schema is AnalyticalPlan:
            plan = self._build_deterministic_plan(user_prompt)
            return LLMResponse(text=plan.model_dump_json(), parsed=plan, usage=TokenUsage(30, 40, 70))  # type: ignore[arg-type]

        if schema is SQLGenerationOutput:
            sql_out = self._build_deterministic_sql(user_prompt)
            return LLMResponse(text=sql_out.model_dump_json(), parsed=sql_out, usage=TokenUsage(35, 35, 70))  # type: ignore[arg-type]

        if schema is GroundedNarrativeOutput:
            narr = self._build_grounded_narrative(user_prompt)
            return LLMResponse(text=narr.model_dump_json(), parsed=narr, usage=TokenUsage(40, 50, 90))  # type: ignore[arg-type]

        raise ValueError(f"Unsupported structured schema '{schema.__name__}' in MockLLMProvider.")

    def _build_deterministic_plan(self, user_prompt: str) -> AnalyticalPlan:
        question = _extract_tag_text(user_prompt, "untrusted_user_question").lower()
        schema_ctx = _extract_tag_json(user_prompt, "untrusted_schema_metadata")
        datasets = schema_ctx.get("datasets", [])
        all_ds_ids = [d["dataset_id"] for d in datasets]
        by_table = {d["table_name"]: d for d in datasets}

        # Out-of-scope / non-data requests
        if any(p in question for p in ("weather", "capital of france", "joke", "write a poem")):
            return AnalyticalPlan(
                intent="out_of_scope",
                objective="Inform user that request is outside dataset analytics scope",
                selected_dataset_ids=[],
                required_tools=[],
                chart_preference="none",
            )

        # Follow-up SQL retrieval (EX-05)
        if "generate sql" in question or "show sql" in question or "what sql" in question:
            return AnalyticalPlan(
                intent="sql_generation",
                objective="Retrieve previously executed validated SQL",
                selected_dataset_ids=all_ds_ids,
                required_tools=["retrieve_conversation_context"],
                chart_preference="none",
            )

        # Anomaly detection (EX-06)
        if "anomal" in question or "outlier" in question:
            sales_ds = by_table.get("sales") or (datasets[0] if datasets else None)
            return AnalyticalPlan(
                intent="anomaly_detection",
                objective="Detect statistical anomalies using IQR, MAD, and Isolation Forest",
                selected_dataset_ids=[sales_ds["dataset_id"]] if sales_ds else all_ds_ids,
                required_tools=["detect_anomalies"],
                chart_preference="box",
            )

        # Data quality
        if "quality" in question or "missing value" in question or "duplicate" in question:
            target = datasets[0]["dataset_id"] if datasets else ""
            return AnalyticalPlan(
                intent="data_quality",
                objective="Inspect deterministic data quality diagnostics",
                selected_dataset_ids=[target] if target else [],
                required_tools=["get_data_quality"],
                chart_preference="none",
            )

        # Dataset summary
        if "summarize" in question or "dataset summary" in question or "overview" in question:
            return AnalyticalPlan(
                intent="dataset_summary",
                objective="Summarize active dataset schemas and profile statistics",
                selected_dataset_ids=all_ds_ids[:1],
                required_tools=["get_dataset_profile"],
                chart_preference="none",
            )

        # Contextual chart re-render or second-highest follow-up
        if (
            "as a bar chart" in question or "as a pie chart" in question or "as a line chart" in question
        ) and (
            any(ref in question for ref in ("that", "this", "it", "previous")) or len(question.split()) <= 6
        ):
            pref = "pie" if "pie" in question else ("line" if "line" in question else "bar")
            return AnalyticalPlan(
                intent="contextual_follow_up",
                objective="Re-visualize or refine the previous analytical result",
                selected_dataset_ids=all_ds_ids[:1],
                required_tools=["retrieve_conversation_context", "generate_chart"],
                chart_preference=pref,
            )

        if "second-highest" in question or "second highest" in question:
            sales_ds = by_table.get("sales") or (datasets[0] if datasets else None)
            return AnalyticalPlan(
                intent="contextual_follow_up",
                objective="Identify the second-highest ranked region by revenue",
                selected_dataset_ids=[sales_ds["dataset_id"]] if sales_ds else all_ds_ids,
                relevant_columns=["region", "revenue"],
                group_by=["region"],
                aggregations=["SUM(revenue)"],
                required_tools=["execute_sql", "generate_chart"],
                chart_preference="bar",
            )

        # Monthly trends (EX-02 + generic temporal datasets)
        if "monthly" in question or "trend" in question:
            target_ds = by_table.get("sales") or (datasets[0] if datasets else None)
            if target_ds and target_ds["table_name"] == "sales":
                rel_cols = ["order_date", "revenue"]
                aggs = ["SUM(revenue)", "COUNT(*)"]
            elif target_ds:
                t_cols = target_ds.get("columns", [])
                dcol = next(
                    (c["column"] for c in t_cols if c["classification"] == "temporal"),
                    "date",
                )
                mcol = next(
                    (
                        c["column"]
                        for c in t_cols
                        if c["classification"] == "numeric"
                        and any(
                            h in c["column"].lower()
                            for h in ("revenue", "billing", "sales", "amount", "profit")
                        )
                    ),
                    next((c["column"] for c in t_cols if c["classification"] == "numeric"), "value"),
                )
                rel_cols = [dcol, mcol]
                aggs = [f"SUM({mcol})", "COUNT(*)"]
            else:
                rel_cols = ["order_date", "revenue"]
                aggs = ["SUM(revenue)", "COUNT(*)"]
            return AnalyticalPlan(
                intent="time_series",
                objective="Compute monthly totals and chronological trends",
                selected_dataset_ids=[target_ds["dataset_id"]] if target_ds else all_ds_ids,
                relevant_columns=rel_cols,
                group_by=["month"],
                aggregations=aggs,
                sort_by="month",
                sort_direction="asc",
                required_tools=["execute_sql", "generate_chart", "generate_pandas_reference"],
                chart_preference="line",
            )

        # Top customers (EX-04)
        if "top" in question and "customer" in question:
            selected = [d["dataset_id"] for d in (by_table.get("sales"), by_table.get("customers")) if d]
            return AnalyticalPlan(
                intent="multi_dataset_analysis" if len(selected) > 1 else "ranking",
                objective="Rank top five customers by total revenue",
                selected_dataset_ids=selected or all_ds_ids,
                relevant_columns=["customer_id", "customer_name", "revenue"],
                group_by=["customer_id", "customer_name"],
                aggregations=["SUM(revenue)", "COUNT(*)"],
                sort_by="total_revenue",
                sort_direction="desc",
                limit=5,
                required_tools=["execute_sql", "generate_chart", "generate_pandas_reference"],
                chart_preference="bar",
            )

        # Underperforming entities (generalized across sales+products OR arbitrary renamed datasets)
        if (
            "underperforming" in question
            or "underperform" in question
            or ("low" in question or "worst" in question)
            and any(w in question for w in ("product", "item", "service", "department", "sku"))
        ):
            if "sales" in by_table or "products" in by_table:
                selected = [d["dataset_id"] for d in (by_table.get("sales"), by_table.get("products")) if d]
                return AnalyticalPlan(
                    intent="multi_dataset_analysis" if len(selected) > 1 else "ranking",
                    objective="Identify underperforming products ranked ascending by total profit",
                    selected_dataset_ids=selected or all_ds_ids,
                    relevant_columns=["product_id", "product_name", "profit", "revenue"],
                    group_by=["product_id", "product_name"],
                    aggregations=["SUM(profit)", "SUM(revenue)"],
                    sort_by="total_profit",
                    sort_direction="asc",
                    assumptions=[
                        "Defined 'underperforming' using lowest cumulative net profit "
                        "(total_profit ascending)."
                    ],
                    required_tools=["execute_sql", "generate_chart", "generate_pandas_reference"],
                    chart_preference="bar",
                )
            resolved = _extract_tag_json(user_prompt, "resolved_business_metric")
            metric_cols = list(resolved.get("primary_columns") or [])
            entity_cols = list(resolved.get("entity_columns") or [])
            return AnalyticalPlan(
                intent="ranking",
                objective=f"Identify underperforming entities using {resolved.get('metric_label', 'profit')}",
                selected_dataset_ids=list(resolved.get("recommended_dataset_ids") or all_ds_ids[:1]),
                relevant_columns=[*entity_cols, *metric_cols],
                group_by=entity_cols,
                aggregations=[f"SUM({m})" for m in metric_cols[:1]],
                sort_direction="asc",
                required_tools=["execute_sql", "generate_chart", "generate_pandas_reference"],
                chart_preference="bar",
            )

        # Highest revenue region (EX-01)
        if "region" in question and "revenue" in question:
            sales_ds = by_table.get("sales") or (datasets[0] if datasets else None)
            return AnalyticalPlan(
                intent="ranking",
                objective="Rank regions by total revenue descending",
                selected_dataset_ids=[sales_ds["dataset_id"]] if sales_ds else all_ds_ids,
                relevant_columns=["region", "revenue"],
                group_by=["region"],
                aggregations=["SUM(revenue)", "COUNT(*)"],
                sort_by="total_revenue",
                sort_direction="desc",
                required_tools=["execute_sql", "generate_chart", "generate_pandas_reference"],
                chart_preference="bar",
            )

        # Category contribution pie / scatter
        if "category" in question and (
            "share" in question or "pie" in question or "contribution" in question
        ):
            selected = [d["dataset_id"] for d in (by_table.get("sales"), by_table.get("products")) if d]
            return AnalyticalPlan(
                intent="visualization",
                objective="Compare revenue contribution across product categories",
                selected_dataset_ids=selected or all_ds_ids,
                relevant_columns=["category", "revenue"],
                group_by=["category"],
                aggregations=["SUM(revenue)"],
                required_tools=["execute_sql", "generate_chart"],
                chart_preference="pie",
            )

        if "quantity" in question and "revenue" in question and "scatter" in question:
            sales_ds = by_table.get("sales") or (datasets[0] if datasets else None)
            return AnalyticalPlan(
                intent="visualization",
                objective="Inspect relationship between order quantity and revenue",
                selected_dataset_ids=[sales_ds["dataset_id"]] if sales_ds else all_ds_ids,
                relevant_columns=["quantity", "revenue"],
                required_tools=["execute_sql", "generate_chart"],
                chart_preference="scatter",
            )

        # Default business question -> aggregate first numeric by first categorical
        if datasets:
            ds = datasets[0]
            cols = ds.get("columns", [])
            num = next((c["column"] for c in cols if c["classification"] == "numeric"), None)
            cat = next((c["column"] for c in cols if c["classification"] == "categorical"), None)
            if num and cat:
                return AnalyticalPlan(
                    intent="business_question",
                    objective=f"Aggregate {num} by {cat}",
                    selected_dataset_ids=[ds["dataset_id"]],
                    relevant_columns=[cat, num],
                    group_by=[cat],
                    aggregations=[f"SUM({num})"],
                    required_tools=["execute_sql", "generate_chart"],
                    chart_preference="bar",
                )

        return AnalyticalPlan(
            intent="clarification_needed",
            objective="Clarify target metrics and columns",
            selected_dataset_ids=all_ds_ids[:1],
            needs_clarification=True,
            clarification_question="Which metric and grouping column would you like to analyze?",
            chart_preference="none",
        )

    def _build_deterministic_sql(self, user_prompt: str) -> SQLGenerationOutput:
        question = _extract_tag_text(user_prompt, "untrusted_user_question").lower()
        schema_ctx = _extract_tag_json(user_prompt, "untrusted_schema_metadata")
        tables = {d["table_name"]: d for d in schema_ctx.get("datasets", [])}

        if "second-highest" in question or "second highest" in question:
            return SQLGenerationOutput(
                sql=(
                    "SELECT region, ROUND(SUM(revenue), 2) AS total_revenue, COUNT(*) AS order_count "
                    "FROM sales GROUP BY region ORDER BY total_revenue DESC LIMIT 5"
                ),
                rationale=(
                    "Aggregate regional revenue ordered descending to inspect top and second-highest regions."
                ),
            )

        if "monthly" in question or "trend" in question:
            if "sales" in tables:
                return SQLGenerationOutput(
                    sql=(
                        "SELECT STRFTIME(order_date, '%Y-%m') AS month, "
                        "ROUND(SUM(revenue), 2) AS total_revenue, COUNT(*) AS order_count "
                        "FROM sales GROUP BY 1 ORDER BY 1"
                    ),
                    rationale="Group sales transactions by YYYY-MM month and sum revenue chronologically.",
                )
            first_tbl = next(iter(tables.values()), None)
            if first_tbl:
                tname = first_tbl["table_name"]
                t_cols = first_tbl.get("columns", [])
                dcol = next((c["column"] for c in t_cols if c["classification"] == "temporal"), None)
                mcol = next(
                    (
                        c["column"]
                        for c in t_cols
                        if c["classification"] == "numeric"
                        and any(
                            h in c["column"].lower()
                            for h in ("revenue", "billing", "sales", "amount", "profit")
                        )
                    ),
                    next((c["column"] for c in t_cols if c["classification"] == "numeric"), None),
                )
                if dcol and mcol:
                    return SQLGenerationOutput(
                        sql=(
                            f"SELECT STRFTIME({dcol}, '%Y-%m') AS month, "
                            f"ROUND(SUM({mcol}), 2) AS total_{mcol}, COUNT(*) AS row_count "
                            f"FROM {tname} GROUP BY 1 ORDER BY 1"
                        ),
                        rationale=f"Group {tname} chronologically by {dcol} month and sum {mcol}.",
                    )

        if "top" in question and "customer" in question:
            if "customers" in tables and "sales" in tables:
                return SQLGenerationOutput(
                    sql=(
                        "SELECT c.customer_id, c.customer_name, c.customer_segment, "
                        "ROUND(SUM(s.revenue), 2) AS total_revenue, COUNT(*) AS order_count "
                        "FROM sales s JOIN customers c ON s.customer_id = c.customer_id "
                        "GROUP BY c.customer_id, c.customer_name, c.customer_segment "
                        "ORDER BY total_revenue DESC LIMIT 5"
                    ),
                    rationale=(
                        "Join sales with customers on confirmed customer_id key and rank top 5 by revenue."
                    ),
                )
            return SQLGenerationOutput(
                sql=(
                    "SELECT customer_id, ROUND(SUM(revenue), 2) AS total_revenue, COUNT(*) AS order_count "
                    "FROM sales GROUP BY customer_id ORDER BY total_revenue DESC LIMIT 5"
                ),
                rationale="Rank top 5 customer_id entries by total revenue.",
            )

        if (
            "underperforming" in question
            or "underperform" in question
            or (
                ("low" in question or "worst" in question)
                and any(w in question for w in ("product", "item", "service", "department", "sku"))
            )
        ):
            if "products" in tables and "sales" in tables:
                return SQLGenerationOutput(
                    sql=(
                        "SELECT p.product_id, p.product_name, p.category, "
                        "ROUND(SUM(s.revenue), 2) AS total_revenue, "
                        "ROUND(SUM(s.cost), 2) AS total_cost, "
                        "ROUND(SUM(s.profit), 2) AS total_profit, "
                        "COUNT(*) AS order_count "
                        "FROM sales s JOIN products p ON s.product_id = p.product_id "
                        "GROUP BY p.product_id, p.product_name, p.category "
                        "HAVING ROUND(SUM(s.profit), 2) < 0 "
                        "ORDER BY total_profit ASC"
                    ),
                    rationale=(
                        "Join sales with products on product_id and filter negative cumulative net profit."
                    ),
                    assumptions=[
                        "Underperformance measured by negative cumulative net profit "
                        "(HAVING ROUND(SUM(profit), 2) < 0)."
                    ],
                )
            if "sales" in tables:
                return SQLGenerationOutput(
                    sql=(
                        "SELECT product_id, ROUND(SUM(revenue), 2) AS total_revenue, "
                        "ROUND(SUM(profit), 2) AS total_profit "
                        "FROM sales GROUP BY product_id ORDER BY total_profit ASC"
                    ),
                    rationale="Rank products ascending by total net profit.",
                )
            resolved = _extract_tag_json(user_prompt, "resolved_business_metric")
            first_tbl = next(iter(tables.values()), None)
            if first_tbl:
                tname = first_tbl["table_name"]
                cols = first_tbl.get("columns", [])
                entities = [
                    c for c in resolved.get("entity_columns", []) if any(x["column"] == c for x in cols)
                ]
                if not entities:
                    cat = next(
                        (c["column"] for c in cols if c["classification"] in ("categorical", "identifier")),
                        None,
                    )
                    entities = [cat] if cat else []
                derived = resolved.get("derived_profit")
                metric_cols = list(resolved.get("primary_columns") or [])
                if derived and len(derived) == 2 and entities:
                    g = ", ".join(entities)
                    rev_c, cost_c = derived[0], derived[1]
                    return SQLGenerationOutput(
                        sql=(
                            f"SELECT {g}, ROUND(SUM({rev_c}) - SUM({cost_c}), 2) AS derived_profit "
                            f"FROM {tname} GROUP BY {g} "
                            f"HAVING ROUND(SUM({rev_c}) - SUM({cost_c}), 2) < 0 ORDER BY derived_profit ASC"
                        ),
                        rationale=f"Compute derived profit SUM({rev_c}) - SUM({cost_c}) per {g}.",
                    )
                if metric_cols and entities:
                    g = ", ".join(entities)
                    m = metric_cols[0]
                    having_clause = (
                        f" HAVING ROUND(SUM({m}), 2) < 0"
                        if "negative aggregate profit" in str(resolved.get("metric_label", "")).lower()
                        else ""
                    )
                    return SQLGenerationOutput(
                        sql=(
                            f"SELECT {g}, ROUND(SUM({m}), 2) AS total_{m} "
                            f"FROM {tname} GROUP BY {g}{having_clause} ORDER BY total_{m} ASC"
                        ),
                        rationale=f"Evaluate underperformance across {g} via SUM({m}).",
                    )

        if "category" in question and "products" in tables and "sales" in tables:
            return SQLGenerationOutput(
                sql=(
                    "SELECT p.category, ROUND(SUM(s.revenue), 2) AS total_revenue "
                    "FROM sales s JOIN products p ON s.product_id = p.product_id "
                    "GROUP BY p.category ORDER BY total_revenue DESC"
                ),
                rationale="Aggregate revenue across product categories via confirmed product_id join.",
            )

        if "quantity" in question and "revenue" in question and "scatter" in question:
            return SQLGenerationOutput(
                sql="SELECT order_id, quantity, revenue FROM sales ORDER BY revenue DESC LIMIT 200",
                rationale="Select quantity and revenue pairs for scatter analysis.",
            )

        if "region" in question and "sales" in tables:
            return SQLGenerationOutput(
                sql=(
                    "SELECT region, ROUND(SUM(revenue), 2) AS total_revenue, COUNT(*) AS order_count "
                    "FROM sales GROUP BY region ORDER BY total_revenue DESC"
                ),
                rationale="Sum revenue and count orders per region sorted descending.",
            )

        first_tbl = next(iter(tables.values()), None)
        if first_tbl:
            cols = first_tbl.get("columns", [])
            num = next((c["column"] for c in cols if c["classification"] == "numeric"), None)
            cat = next((c["column"] for c in cols if c["classification"] == "categorical"), None)
            tname = first_tbl["table_name"]
            if num and cat:
                return SQLGenerationOutput(
                    sql=(
                        f"SELECT {cat}, ROUND(SUM({num}), 2) AS total_{num}, COUNT(*) AS row_count "
                        f"FROM {tname} GROUP BY {cat} ORDER BY total_{num} DESC"
                    ),
                    rationale=f"Aggregate {num} grouped by {cat}.",
                )
            return SQLGenerationOutput(
                sql=f"SELECT * FROM {tname} LIMIT 25",
                rationale=f"Inspect sample rows from {tname}.",
            )
        return SQLGenerationOutput(sql="SELECT 1 AS empty", rationale="No datasets available.")

    def _build_grounded_narrative(self, user_prompt: str) -> GroundedNarrativeOutput:
        verified = _extract_tag_json(user_prompt, "verified_tool_results")
        question = _extract_tag_text(user_prompt, "untrusted_user_question").lower()
        rows = verified.get("rows") or []
        anomalies = verified.get("anomalies") or []
        quality = verified.get("quality_report")
        profile = verified.get("profile")

        if anomalies:
            top = anomalies[:3]
            highlights = [
                (
                    f"{item.get('record_id') or 'row ' + str(item.get('row_index'))} "
                    f"({item.get('column_name')}={item.get('observed_value')} via {item.get('method')})"
                )
                for item in top
            ]
            return GroundedNarrativeOutput(
                answer=(
                    f"Detected {len(anomalies)} statistical anomaly finding(s). "
                    f"Key flagged observations: {'; '.join(highlights)}."
                ),
                insights=[item.get("explanation", "") for item in top if item.get("explanation")],
                methodology=(
                    "Evaluated numeric non-identifier columns using IQR, "
                    "MAD Modified Z-Score, and Isolation Forest."
                ),
                assumptions=["Identifier columns were excluded from statistical outlier scoring."],
                limitations=[
                    "Statistical outliers represent unusual distributions, not automatically data errors."
                ],
                follow_up_suggestions=[
                    "Show the underlying SQL data for these flagged orders",
                    "Inspect data quality checks for this dataset",
                ],
            )

        if quality:
            score = quality.get("quality_score")
            findings = quality.get("findings", [])
            return GroundedNarrativeOutput(
                answer=f"Data quality score is {score}/100 with {len(findings)} deterministic finding(s).",
                insights=[f.get("explanation", "") for f in findings[:4]],
                methodology=(
                    "Evaluated missingness, duplicate rows, constant columns, "
                    "mixed types, and date format consistency."
                ),
                assumptions=["Original dataset values were analyzed without automated mutation."],
                limitations=[
                    "Quality checks assess structural and statistical patterns "
                    "rather than external business validity."
                ],
                follow_up_suggestions=["Summarize descriptive statistics for this dataset"],
            )

        if profile:
            return GroundedNarrativeOutput(
                answer=(
                    f"Dataset '{profile.get('table_name')}' contains {profile.get('row_count')} rows "
                    f"across {profile.get('column_count')} columns "
                    f"(quality score {profile.get('quality_score')}/100)."
                ),
                insights=[
                    f"Missing values: {profile.get('missing_value_count')}; "
                    f"duplicate rows: {profile.get('duplicate_row_count')}."
                ],
                methodology="Computed bounded per-column descriptive statistics from validated CSV records.",
                assumptions=["Types inferred from full column scans preserving leading-zero identifiers."],
                limitations=["High-cardinality distributions are bounded to top 10 values."],
                follow_up_suggestions=[
                    "Which region generated the highest revenue?",
                    "Detect anomalies in the dataset.",
                ],
            )

        if not rows:
            return GroundedNarrativeOutput(
                answer="No matching records were found for the requested analytical filters.",
                insights=["The executed query returned 0 rows."],
                methodology="Executed validated read-only DuckDB SQL query.",
                assumptions=[],
                limitations=["Zero-row output may indicate overly restrictive filters or empty slices."],
                follow_up_suggestions=["Show overall dataset summary"],
            )

        first = rows[0]
        if ("second-highest" in question or "second highest" in question) and len(rows) >= 2:
            second = rows[1]
            summary_parts = [f"{k}={v}" for k, v in second.items()]
            answer = (
                f"The second-highest entry is {', '.join(summary_parts)} "
                f"(trailing {list(first.values())[0]})."
            )
        else:
            summary_parts = [f"{k}={v}" for k, v in first.items()]
            answer = f"Top result: {', '.join(summary_parts)} (across {len(rows)} returned row(s))."

        insights = [", ".join(f"{k}={v}" for k, v in row.items()) for row in rows[:5]]
        return GroundedNarrativeOutput(
            answer=answer,
            insights=insights,
            methodology="Executed SQLGlot-validated read-only DuckDB SQL against session-isolated datasets.",
            assumptions=["Calculations reflect uploaded session data without external adjustments."],
            limitations=["Results are capped at the configured query row limit."],
            follow_up_suggestions=[
                "Generate SQL for this analysis",
                "Show monthly sales trends",
                "Detect anomalies in the dataset",
            ],
        )
