"""10-stage bounded LangGraph analytical workflow nodes."""

from __future__ import annotations

import json
import re
import time
from dataclasses import asdict
from typing import Any

import sqlglot
from sqlglot import exp

from app.agents.state import AgentState
from app.core.config import Settings
from app.core.exceptions import AppError
from app.core.ids import generate_id
from app.providers.base import BaseLLMProvider, TokenUsage
from app.providers.prompts import (
    build_answer_prompts,
    build_planner_prompts,
    build_sql_prompts,
    serialize_schema_context,
)
from app.repositories.conversation_repo import ConversationRepository
from app.repositories.dataset_repo import DatasetRepository
from app.repositories.relationship_repo import RelationshipRepository
from app.schemas.chat import (
    AnalyticalEvidence,
    AnalyticalPlan,
    ChatAnalysisResponse,
    ExecutionMetaSchema,
    GroundedNarrativeOutput,
    SQLGenerationOutput,
    TokenUsageSchema,
)
from app.schemas.dataset import ColumnSchema, DatasetSummary
from app.schemas.relationship import RelationshipSchema
from app.services.grounding import (
    build_deterministic_fallback_narrative,
    serialize_computed_summary,
    verify_narrative_grounding,
)
from app.services.metric_resolver import (
    MetricResolution,
    MetricResolver,
    validate_sql_metric_alignment,
)
from app.tools.registry import AnalyticalToolRegistry

_TREND_Q_RE = re.compile(
    r"\b(?:monthly|weekly|daily|quarterly|annual|trend|trends|over\s+time|time[- ]?series)\b",
    re.IGNORECASE,
)
_FOLLOWUP_SQL_Q_RE = re.compile(
    r"\b(?:generate|show|give|provide|display|what\s+(?:is|was))\s+(?:the\s+)?sql\b",
    re.IGNORECASE,
)
_NEW_SQL_TOPIC_RE = re.compile(
    r"\b(?:region|monthly|customer|product|category|segment|sales\s+by|revenue\s+by|trend|anomal)\b",
    re.IGNORECASE,
)


def _resolution_from_dict(raw: dict[str, Any] | None) -> MetricResolution | None:
    if not raw:
        return None
    derived = raw.get("derived_profit")
    return MetricResolution(
        concept=str(raw.get("concept", "general")),
        explicit_user_metric=bool(raw.get("explicit_user_metric", False)),
        metric_label=str(raw.get("metric_label", "")),
        primary_columns=list(raw.get("primary_columns") or []),
        required_sql_columns=list(raw.get("required_sql_columns") or []),
        derived_profit=(
            (str(derived[0]), str(derived[1]))
            if isinstance(derived, (list, tuple)) and len(derived) == 2
            else None
        ),
        entity_columns=list(raw.get("entity_columns") or []),
        recommended_dataset_ids=list(raw.get("recommended_dataset_ids") or []),
        sql_guidance=str(raw.get("sql_guidance") or ""),
        definition_disclosure=str(raw.get("definition_disclosure") or ""),
        requires_profit_alignment=bool(raw.get("requires_profit_alignment", False)),
        requires_negative_or_asc=bool(raw.get("requires_negative_or_asc", False)),
        needs_clarification=bool(raw.get("needs_clarification", False)),
        clarification_question=raw.get("clarification_question"),
    )


def _accumulate_usage(existing: dict[str, int] | None, usage: TokenUsage) -> dict[str, int]:
    cur = dict(existing or {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0})
    cur["prompt_tokens"] += usage.prompt_tokens
    cur["completion_tokens"] += usage.completion_tokens
    cur["total_tokens"] += usage.total_tokens
    return cur


def _record_stage(state: AgentState, stage_name: str, started: float) -> dict[str, int]:
    timings = dict(state.get("stage_durations_ms") or {})
    timings[stage_name] = timings.get(stage_name, 0) + round((time.perf_counter() - started) * 1000)
    return timings


def _check_unconfirmed_many_to_many_joins(
    sql: str,
    relationships: list[dict[str, Any]],
) -> str | None:
    """Block SQL joining tables on unconfirmed many-to-many relationships with multiplication risk."""
    try:
        tree = sqlglot.parse_one(sql, read="duckdb")
    except Exception:
        return None
    if not isinstance(tree, exp.Select):
        return None

    from_clause = tree.args.get("from_")
    joins = tree.args.get("joins") or []
    if not joins or not isinstance(from_clause, exp.From):
        return None

    alias_to_table: dict[str, str] = {}
    for tbl in tree.find_all(exp.Table):
        if isinstance(tbl.this, exp.Identifier):
            tname = tbl.name.lower()
            alias_to_table[tbl.alias_or_name.lower()] = tname
            alias_to_table[tname] = tname

    rel_lookup: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    for r in relationships:
        lt, lc = str(r["left_table"]).lower(), str(r["left_column"]).lower()
        rt, rc = str(r["right_table"]).lower(), str(r["right_column"]).lower()
        rel_lookup[(lt, lc, rt, rc)] = r
        rel_lookup[(rt, rc, lt, lc)] = r

    for join in joins:
        on_expr = join.args.get("on")
        if (
            isinstance(on_expr, exp.EQ)
            and isinstance(on_expr.left, exp.Column)
            and isinstance(on_expr.right, exp.Column)
        ):
            lt_ref = alias_to_table.get((on_expr.left.table or "").lower(), "")
            rt_ref = alias_to_table.get((on_expr.right.table or "").lower(), "")
            lc = on_expr.left.name.lower()
            rc = on_expr.right.name.lower()
            if lt_ref and rt_ref:
                rel = rel_lookup.get((lt_ref, lc, rt_ref, rc))
                if rel and rel.get("cardinality") == "many_to_many" and not rel.get("confirmed"):
                    return (
                        f"Join between '{lt_ref}.{lc}' and '{rt_ref}.{rc}' uses an unconfirmed "
                        "many-to-many relationship that may multiply rows unexpectedly. "
                        "Join on a confirmed key or confirm the relationship first."
                    )
    return None


class AgentNodes:
    """Encapsulates all 10 stages of the DataLens AI LangGraph workflow."""

    def __init__(
        self,
        *,
        settings: Settings,
        llm_provider: BaseLLMProvider,
        tools: AnalyticalToolRegistry,
        dataset_repo: DatasetRepository,
        relationship_repo: RelationshipRepository,
        conversation_repo: ConversationRepository,
    ) -> None:
        self._settings = settings
        self._llm = llm_provider
        self._tools = tools
        self._dataset_repo = dataset_repo
        self._rel_repo = relationship_repo
        self._conv_repo = conversation_repo

    def stage_1_understand_question(self, state: AgentState) -> AgentState:
        started = time.perf_counter()
        sid = state["session_id"]
        tool_durations = dict(state.get("tool_durations_ms") or {})

        ctx, ctx_ms = self._tools.invoke("retrieve_conversation_context", sid)
        tool_durations["retrieve_conversation_context"] = ctx_ms

        datasets, ds_ms = self._tools.invoke("list_datasets", sid)
        tool_durations["list_datasets"] = ds_ms

        rels, rel_ms = self._tools.invoke("get_dataset_relationships", sid)
        tool_durations["get_dataset_relationships"] = rel_ms

        prev_run = ctx.get("latest_sql_run")
        if state.get("previous_analysis_id"):
            explicit_run = self._conv_repo.get_analysis_run(sid, state["previous_analysis_id"] or "")
            if explicit_run and explicit_run.response:
                prev_run = explicit_run.response.model_dump()

        if not datasets:
            return {
                "recent_history": ctx.get("recent_messages", []),
                "previous_sql_run": prev_run,
                "all_datasets": [],
                "relationships": [],
                "tool_durations_ms": tool_durations,
                "route_action": "fail",
                "intent": "clarification_needed",
                "error_info": {
                    "code": "NO_DATASETS_IN_SESSION",
                    "message": "Please upload at least one CSV dataset before asking analytical questions.",
                },
                "stage_durations_ms": _record_stage(state, "1_understand_question", started),
            }

        return {
            "recent_history": ctx.get("recent_messages", []),
            "previous_sql_run": prev_run,
            "all_datasets": datasets,
            "relationships": rels,
            "tool_durations_ms": tool_durations,
            "stage_durations_ms": _record_stage(state, "1_understand_question", started),
        }

    def stage_2_select_datasets(self, state: AgentState) -> AgentState:
        if state.get("route_action") == "fail":
            return state
        started = time.perf_counter()

        all_ds = [DatasetSummary.model_validate(d) for d in state.get("all_datasets", [])]
        by_id = {d.dataset_id: d for d in all_ds}

        requested_ids = state.get("requested_dataset_ids")
        if requested_ids:
            invalid = [did for did in requested_ids if did not in by_id]
            if invalid:
                raise AppError(
                    status_code=404,
                    code="DATASET_NOT_FOUND",
                    message=f"Selected dataset(s) not found in active session: {', '.join(invalid)}.",
                )
            scoped_datasets = [by_id[did] for did in requested_ids]
        else:
            scoped_datasets = all_ds

        cols_by_ds: dict[str, list[ColumnSchema]] = {ds.dataset_id: ds.columns for ds in scoped_datasets}
        rels = [RelationshipSchema.model_validate(r) for r in state.get("relationships", [])]
        resolution = MetricResolver().resolve(
            question=state["question"],
            datasets=scoped_datasets,
            relationships=rels,
        )
        schema_json = serialize_schema_context(
            scoped_datasets,
            cols_by_ds,
            rels,
            include_sample_values=self._settings.llm_send_sample_values,
        )

        sys_prompt, usr_prompt = build_planner_prompts(
            question=state["question"],
            schema_context_json=schema_json,
            recent_history=state.get("recent_history", []),
            resolved_metric_json=json.dumps(resolution.to_prompt_dict(), ensure_ascii=True),
        )
        llm_res = self._llm.generate_structured(
            system_prompt=sys_prompt,
            user_prompt=usr_prompt,
            schema=AnalyticalPlan,
        )
        assert llm_res.parsed is not None
        plan = llm_res.parsed

        # Enforce active session boundary: filter out any hallucinated dataset IDs
        valid_selected_ids = [did for did in plan.selected_dataset_ids if did in by_id]
        if not requested_ids and resolution.concept == "underperformance":
            for rec_did in resolution.recommended_dataset_ids:
                if rec_did in by_id and rec_did not in valid_selected_ids:
                    valid_selected_ids.append(rec_did)
        if not valid_selected_ids and scoped_datasets and plan.intent != "out_of_scope":
            valid_selected_ids = [scoped_datasets[0].dataset_id]
        plan.selected_dataset_ids = valid_selected_ids

        selected_objs = [by_id[did] for did in valid_selected_ids] or scoped_datasets
        selected_schema_json = serialize_schema_context(
            selected_objs,
            cols_by_ds,
            rels,
            include_sample_values=self._settings.llm_send_sample_values,
        )

        return {
            "selected_datasets": [d.model_dump() for d in selected_objs],
            "columns_by_dataset": {k: [c.model_dump() for c in v] for k, v in cols_by_ds.items()},
            "schema_context_json": selected_schema_json,
            "intent": plan.intent,
            "plan": plan.model_dump(),
            "metric_resolution": asdict(resolution),
            "token_usage": _accumulate_usage(state.get("token_usage"), llm_res.usage),
            "stage_durations_ms": _record_stage(state, "2_select_datasets", started),
        }

    def stage_3_plan_analysis(self, state: AgentState) -> AgentState:
        if state.get("route_action") == "fail":
            return state
        started = time.perf_counter()
        plan = AnalyticalPlan.model_validate(state["plan"])
        resolution = _resolution_from_dict(state.get("metric_resolution"))
        warnings = list(state.get("warnings") or [])
        req_chart = state.get("requested_chart_preference")
        if req_chart and req_chart != "auto":
            plan.chart_preference = req_chart  # type: ignore[assignment]

        if state.get("requested_chart_preference"):
            plan.chart_preference = state["requested_chart_preference"]  # type: ignore[assignment]

        if (
            resolution
            and resolution.needs_clarification
            and plan.intent
            not in (
                "out_of_scope",
                "sql_generation",
                "anomaly_detection",
                "data_quality",
                "dataset_summary",
            )
        ):
            plan.needs_clarification = True
            if resolution.clarification_question and not plan.clarification_question:
                plan.clarification_question = resolution.clarification_question

        # Prevent small models from misrouting performance/underperformance SQL questions to anomaly scans
        q_lower = state["question"].lower()
        if (
            resolution
            and resolution.concept == "underperformance"
            and not resolution.needs_clarification
            and resolution.primary_columns
            and "anomal" not in q_lower
            and "outlier" not in q_lower
            and plan.intent in ("anomaly_detection", "data_quality", "dataset_summary", "business_question")
        ):
            plan.intent = (
                "multi_dataset_analysis" if len(state.get("selected_datasets", [])) > 1 else "ranking"
            )
            plan.required_tools = ["execute_sql", "generate_chart", "generate_pandas_reference"]

        # Ensure time-series / monthly trend questions route to SQL + line chart rather than anomaly scans
        if (
            _TREND_Q_RE.search(q_lower)
            and "anomal" not in q_lower
            and "outlier" not in q_lower
            and plan.intent not in ("time_series", "out_of_scope")
        ):
            plan.intent = "time_series"
            plan.needs_clarification = False
            plan.clarification_question = None
            plan.required_tools = ["execute_sql", "generate_chart", "generate_pandas_reference"]
            if plan.chart_preference == "auto":
                plan.chart_preference = "line"

        # Ensure explicit anomaly scans invoke AnomalyDetector cleanly without false clarification stalls
        if (
            ("anomal" in q_lower or "outlier" in q_lower or plan.intent == "anomaly_detection")
            and state.get("selected_datasets")
            and plan.intent != "out_of_scope"
        ):
            plan.intent = "anomaly_detection"
            plan.needs_clarification = False
            plan.clarification_question = None
            plan.required_tools = ["detect_anomalies"]

        # Retrieve previous validated SQL directly for bare SQL follow-ups ("Generate SQL for this analysis")
        prev_run = state.get("previous_sql_run") or {}
        if (
            prev_run.get("sql")
            and _FOLLOWUP_SQL_Q_RE.search(q_lower)
            and not _NEW_SQL_TOPIC_RE.search(q_lower)
        ):
            plan.intent = "sql_generation"
            plan.needs_clarification = False
            plan.clarification_question = None
            plan.required_tools = ["retrieve_conversation_context"]

        if (
            resolution
            and resolution.definition_disclosure
            and resolution.definition_disclosure not in plan.assumptions
            and plan.intent
            not in (
                "out_of_scope",
                "sql_generation",
                "anomaly_detection",
                "data_quality",
                "dataset_summary",
            )
        ):
            plan.assumptions.append(resolution.definition_disclosure)

        # Validate requested columns exist across selected datasets
        available_cols = {
            col["column_name"] for ds in state.get("selected_datasets", []) for col in ds.get("columns", [])
        }
        unknown_cols = [c for c in plan.relevant_columns if c not in available_cols and c != "month"]
        if unknown_cols and plan.intent not in (
            "out_of_scope",
            "sql_generation",
            "anomaly_detection",
            "data_quality",
        ):
            plan.relevant_columns = [c for c in plan.relevant_columns if c in available_cols]
            warnings.append(f"Ignored unmapped column reference(s): {', '.join(unknown_cols)}.")

        return {
            "intent": plan.intent,
            "plan": plan.model_dump(),
            "warnings": warnings,
            "stage_durations_ms": _record_stage(state, "3_plan_analysis", started),
        }

    def stage_4_select_tools(self, state: AgentState) -> AgentState:
        if state.get("route_action") == "fail":
            return state
        started = time.perf_counter()
        plan = AnalyticalPlan.model_validate(state["plan"])
        prev_run = state.get("previous_sql_run")

        if plan.needs_clarification:
            route = "clarify"
            tools_list: list[str] = []
        elif plan.intent == "out_of_scope":
            route = "out_of_scope"
            tools_list = []
        elif plan.intent == "sql_generation":
            route = "follow_up_sql" if prev_run and prev_run.get("sql") else "sql"
            tools_list = ["retrieve_conversation_context"] if route == "follow_up_sql" else ["execute_sql"]
        elif (
            plan.intent == "contextual_follow_up"
            and "generate_chart" in plan.required_tools
            and "execute_sql" not in plan.required_tools
            and prev_run
            and prev_run.get("table_rows")
        ):
            route = "follow_up_chart"
            tools_list = ["retrieve_conversation_context", "generate_chart"]
        elif plan.intent == "anomaly_detection":
            route = "anomaly"
            tools_list = ["detect_anomalies"]
        elif plan.intent == "data_quality":
            route = "quality"
            tools_list = ["get_data_quality"]
        elif plan.intent == "dataset_summary":
            route = "profile"
            tools_list = ["get_dataset_profile"]
        else:
            route = "sql"
            tools_list = ["execute_sql", "generate_pandas_reference", "generate_chart"]

        return {
            "route_action": route,
            "selected_tools": tools_list,
            "sql_retries": 0,
            "validation_failures": 0,
            "stage_durations_ms": _record_stage(state, "4_select_tools", started),
        }

    def stage_5_generate_sql(self, state: AgentState) -> AgentState:
        started = time.perf_counter()
        resolution = _resolution_from_dict(state.get("metric_resolution"))
        plan = AnalyticalPlan.model_validate(
            state.get("plan", {"intent": "business_question", "objective": ""})
        )
        resolved_metric_json = (
            json.dumps(resolution.to_prompt_dict(), ensure_ascii=True) if resolution else None
        )
        sys_prompt, usr_prompt = build_sql_prompts(
            question=state["question"],
            plan_json=json.dumps(state.get("plan", {}), ensure_ascii=True),
            schema_context_json=state.get("schema_context_json", "{}"),
            previous_error=state.get("sql_error"),
            resolved_metric_json=resolved_metric_json,
        )
        llm_res = self._llm.generate_structured(
            system_prompt=sys_prompt,
            user_prompt=usr_prompt,
            schema=SQLGenerationOutput,
        )
        assert llm_res.parsed is not None
        sql_text = llm_res.parsed.sql.strip()

        join_risk_err = _check_unconfirmed_many_to_many_joins(sql_text, state.get("relationships", []))
        metric_err = None
        if (
            join_risk_err is None
            and resolution is not None
            and plan.intent
            in (
                "ranking",
                "aggregation",
                "business_question",
                "comparison",
                "multi_dataset_analysis",
            )
        ):
            metric_err = validate_sql_metric_alignment(sql_text, resolution)
        return {
            "generated_sql": sql_text,
            "sql_error": join_risk_err or metric_err,
            "token_usage": _accumulate_usage(state.get("token_usage"), llm_res.usage),
            "stage_durations_ms": _record_stage(state, "5_generate_sql", started),
        }

    def stage_6_validate_and_execute_sql(self, state: AgentState) -> AgentState:
        started = time.perf_counter()
        tool_durations = dict(state.get("tool_durations_ms") or {})
        retries = int(state.get("sql_retries") or 0)
        val_failures = int(state.get("validation_failures") or 0)

        # If Stage 5 flagged an unconfirmed many-to-many join risk or metric mismatch, reject before DuckDB
        if state.get("sql_error"):
            return {
                "sql_retries": retries + 1,
                "validation_failures": val_failures + 1,
                "stage_durations_ms": _record_stage(state, "6_validate_execute_sql", started),
            }

        sql_text = state.get("generated_sql") or ""
        try:
            exec_res, tool_ms = self._tools.invoke(
                "execute_sql",
                state["session_id"],
                {"sql": sql_text},
            )
            tool_durations["execute_sql"] = tool_durations.get("execute_sql", 0) + tool_ms
            return {
                "validated_sql": exec_res["validated_sql"],
                "analytical_columns": exec_res["columns"],
                "analytical_rows": exec_res["rows"],
                "truncated": bool(exec_res["truncated"]),
                "sql_execution_ms": int(exec_res["execution_ms"]),
                "cache_hit": bool(exec_res.get("cache_hit", False)),
                "cache_key_prefix": exec_res.get("cache_key_prefix"),
                "sql_error": None,
                "warnings": list(state.get("warnings") or []) + list(exec_res.get("warnings") or []),
                "tool_outputs": {**dict(state.get("tool_outputs") or {}), "execute_sql": exec_res},
                "tool_durations_ms": tool_durations,
                "stage_durations_ms": _record_stage(state, "6_validate_execute_sql", started),
            }
        except AppError as exc:
            return {
                "sql_error": exc.message,
                "sql_retries": retries + 1,
                "validation_failures": val_failures + 1,
                "tool_durations_ms": tool_durations,
                "stage_durations_ms": _record_stage(state, "6_validate_execute_sql", started),
            }

    def stage_6b_execute_direct_tool(self, state: AgentState) -> AgentState:
        started = time.perf_counter()
        route = state.get("route_action")
        sid = state["session_id"]
        tool_durations = dict(state.get("tool_durations_ms") or {})
        tool_outputs = dict(state.get("tool_outputs") or {})
        selected = state.get("selected_datasets") or state.get("all_datasets") or []
        target_ds_id = selected[0]["dataset_id"] if selected else ""

        if route == "anomaly" and target_ds_id:
            res, ms = self._tools.invoke(
                "detect_anomalies",
                sid,
                {"dataset_id": target_ds_id, "method": "auto"},
            )
            tool_durations["detect_anomalies"] = ms
            tool_outputs["detect_anomalies"] = res
            return {
                "anomalies": res.get("findings", []),
                "charts": res.get("charts", []),
                "warnings": list(state.get("warnings") or []) + list(res.get("warnings") or []),
                "tool_outputs": tool_outputs,
                "tool_durations_ms": tool_durations,
                "stage_durations_ms": _record_stage(state, "6b_direct_tool", started),
            }

        if route == "quality" and target_ds_id:
            res, ms = self._tools.invoke("get_data_quality", sid, {"dataset_id": target_ds_id})
            tool_durations["get_data_quality"] = ms
            tool_outputs["get_data_quality"] = res
            return {
                "tool_outputs": tool_outputs,
                "tool_durations_ms": tool_durations,
                "stage_durations_ms": _record_stage(state, "6b_direct_tool", started),
            }

        if route == "profile" and target_ds_id:
            res, ms = self._tools.invoke("get_dataset_profile", sid, {"dataset_id": target_ds_id})
            tool_durations["get_dataset_profile"] = ms
            tool_outputs["get_dataset_profile"] = res
            return {
                "tool_outputs": tool_outputs,
                "tool_durations_ms": tool_durations,
                "stage_durations_ms": _record_stage(state, "6b_direct_tool", started),
            }

        if route == "follow_up_sql":
            prev = state.get("previous_sql_run") or {}
            return {
                "validated_sql": prev.get("sql"),
                "pandas_code": prev.get("pandas_code"),
                "analytical_columns": prev.get("table_columns", []),
                "analytical_rows": prev.get("table_rows", []),
                "truncated": bool(prev.get("truncated", False)),
                "tool_durations_ms": tool_durations,
                "stage_durations_ms": _record_stage(state, "6b_direct_tool", started),
            }

        if route == "follow_up_chart":
            prev = state.get("previous_sql_run") or {}
            return {
                "validated_sql": prev.get("sql"),
                "pandas_code": prev.get("pandas_code"),
                "analytical_columns": prev.get("table_columns", []),
                "analytical_rows": prev.get("table_rows", []),
                "truncated": bool(prev.get("truncated", False)),
                "tool_durations_ms": tool_durations,
                "stage_durations_ms": _record_stage(state, "6b_direct_tool", started),
            }

        return {"stage_durations_ms": _record_stage(state, "6b_direct_tool", started)}

    def stage_7_verify_results(self, state: AgentState) -> AgentState:
        started = time.perf_counter()
        warnings = list(state.get("warnings") or [])
        tool_durations = dict(state.get("tool_durations_ms") or {})
        tool_outputs = dict(state.get("tool_outputs") or {})
        pandas_code = state.get("pandas_code")

        if state.get("validated_sql") and not pandas_code:
            pd_res, pd_ms = self._tools.invoke(
                "generate_pandas_reference",
                state["session_id"],
                {"sql": state["validated_sql"]},
            )
            tool_durations["generate_pandas_reference"] = pd_ms
            pandas_code = pd_res.code
            if pd_res.code is None:
                warnings.append(pd_res.note)

        # When an underperformance HAVING < 0 query returned 0 rows, run labeled comparison
        rows = state.get("analytical_rows") or []
        resolution = _resolution_from_dict(state.get("metric_resolution"))
        if (
            state.get("route_action") == "sql"
            and state.get("validated_sql")
            and not rows
            and resolution is not None
            and resolution.concept == "underperformance"
        ):
            try:
                tree = sqlglot.parse_one(state["validated_sql"] or "", read="duckdb")
                if isinstance(tree, exp.Select) and tree.args.get("having") is not None:
                    tree.set("having", None)
                    alt_sql = tree.limit(5).sql(dialect="duckdb")
                    alt_res, alt_ms = self._tools.invoke(
                        "execute_sql",
                        state["session_id"],
                        {"sql": alt_sql},
                    )
                    tool_durations["execute_sql_alternative"] = alt_ms
                    alt_rows = alt_res.get("rows") or []
                    if alt_rows:
                        tool_outputs["alternative_comparison"] = alt_rows
                        preview = "; ".join(
                            ", ".join(f"{k}={v}" for k, v in list(r.items())[:3]) for r in alt_rows[:3]
                        )
                        warnings.append(
                            "Zero entities showed negative aggregate profit; labeled lowest-profit "
                            f"comparison (not loss-making): {preview}."
                        )
            except Exception:
                pass

        return {
            "pandas_code": pandas_code,
            "warnings": warnings,
            "tool_outputs": tool_outputs,
            "tool_durations_ms": tool_durations,
            "stage_durations_ms": _record_stage(state, "7_verify_results", started),
        }

    def stage_8_build_visualization(self, state: AgentState) -> AgentState:
        started = time.perf_counter()
        route = state.get("route_action")
        if route in ("anomaly", "quality", "profile", "clarify", "out_of_scope", "follow_up_sql", "fail"):
            return {"stage_durations_ms": _record_stage(state, "8_build_visualization", started)}
        if state.get("sql_error"):
            return {"stage_durations_ms": _record_stage(state, "8_build_visualization", started)}

        plan = AnalyticalPlan.model_validate(state.get("plan", {}))
        pref = plan.chart_preference
        cols = state.get("analytical_columns") or []
        rows = state.get("analytical_rows") or []
        if pref == "none" or not rows or not cols:
            return {"stage_durations_ms": _record_stage(state, "8_build_visualization", started)}

        tool_durations = dict(state.get("tool_durations_ms") or {})
        warnings = list(state.get("warnings") or [])
        charts = list(state.get("charts") or [])
        try:
            chart_spec, c_ms = self._tools.invoke(
                "generate_chart",
                state["session_id"],
                {
                    "chart_type": pref,
                    "columns": cols,
                    "rows": rows,
                    "title": plan.objective[:80] or "Analytical Visualization",
                },
            )
            tool_durations["generate_chart"] = c_ms
            charts.append(chart_spec)
        except AppError as exc:
            if exc.code not in ("CHART_NOT_APPLICABLE",):
                warnings.append(f"Chart omitted: {exc.message}")

        return {
            "charts": charts,
            "warnings": warnings,
            "tool_durations_ms": tool_durations,
            "stage_durations_ms": _record_stage(state, "8_build_visualization", started),
        }

    def stage_9_generate_grounded_answer(self, state: AgentState) -> AgentState:
        started = time.perf_counter()
        route = state.get("route_action")
        warnings = list(state.get("warnings") or [])
        plan = AnalyticalPlan.model_validate(
            state.get("plan", {"intent": "business_question", "objective": "Analysis"})
        )
        selected_ds = state.get("selected_datasets") or state.get("all_datasets") or []
        dataset_names = [d["table_name"] for d in selected_ds]
        cols_used = plan.relevant_columns or state.get("analytical_columns") or []
        token_usage = dict(
            state.get("token_usage") or {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        )

        if route == "fail" and state.get("error_info"):
            err = state["error_info"] or {}
            answer = err.get("message", "Unable to complete analysis.")
            evidence = AnalyticalEvidence(
                datasets_used=[],
                columns_used=[],
                methodology="Pre-execution validation halted because no datasets exist in session.",
                limitations=[answer],
            )
            return {
                "answer": answer,
                "insights": [],
                "evidence": evidence.model_dump(),
                "follow_up_suggestions": ["Upload a CSV file to start analyzing"],
                "stage_durations_ms": _record_stage(state, "9_generate_answer", started),
            }

        if route == "clarify":
            avail = ", ".join(
                f"{d['table_name']}({', '.join(c['column_name'] for c in d.get('columns', [])[:6])})"
                for d in selected_ds
            )
            q_txt = (
                plan.clarification_question
                or "Please clarify which metric and grouping columns you would like to analyze."
            )
            answer = f"{q_txt} Available schema: {avail}."
            evidence = AnalyticalEvidence(
                datasets_used=dataset_names,
                columns_used=[],
                methodology="Requested focused clarification before generating SQL.",
                assumptions=plan.assumptions,
                limitations=["Analysis paused awaiting user clarification."],
            )
            return {
                "answer": answer,
                "insights": [],
                "evidence": evidence.model_dump(),
                "follow_up_suggestions": [],
                "stage_durations_ms": _record_stage(state, "9_generate_answer", started),
            }

        if route == "out_of_scope":
            answer = (
                "I can only answer analytical questions grounded in your uploaded CSV datasets "
                "(aggregations, trends, joins, visualizations, SQL/Pandas code, data quality, and anomalies)."
            )
            evidence = AnalyticalEvidence(
                datasets_used=[],
                columns_used=[],
                methodology="Intent classified as outside tabular dataset analytics.",
                limitations=["Only uploaded session datasets are queried."],
            )
            return {
                "answer": answer,
                "insights": [],
                "evidence": evidence.model_dump(),
                "follow_up_suggestions": [
                    "Which region generated the highest revenue?",
                    "Detect anomalies in the dataset.",
                ],
                "stage_durations_ms": _record_stage(state, "9_generate_answer", started),
            }

        if route == "follow_up_sql":
            prev_sql = state.get("validated_sql")
            if prev_sql:
                answer = (
                    "Here is the exact validated DuckDB SQL executed for your previous analysis:"
                    f"\n\n```sql\n{prev_sql}\n```"
                )
                evidence = AnalyticalEvidence(
                    datasets_used=dataset_names,
                    columns_used=cols_used,
                    validated_sql=prev_sql,
                    methodology=(
                        "Retrieved exact validated SQL directly from the latest "
                        "successful session analysis run."
                    ),
                    row_count_analyzed=len(state.get("analytical_rows") or []),
                )
                return {
                    "answer": answer,
                    "insights": [
                        "Retrieved directly from persisted session analysis history "
                        "without regenerating unrelated SQL."
                    ],
                    "evidence": evidence.model_dump(),
                    "follow_up_suggestions": [
                        "Show monthly sales trends.",
                        "Detect anomalies in the dataset.",
                    ],
                    "stage_durations_ms": _record_stage(state, "9_generate_answer", started),
                }

        if state.get("sql_error"):
            err_msg = state["sql_error"] or "SQL execution failed."
            retries_used = state.get("sql_retries", 0)
            answer = f"Unable to execute a valid SQL query after {retries_used} bounded attempt(s): {err_msg}"
            evidence = AnalyticalEvidence(
                datasets_used=dataset_names,
                columns_used=cols_used,
                methodology=(
                    "Bounded SQL validation and correction halted without fabricating numerical outputs."
                ),
                limitations=[err_msg],
            )
            return {
                "answer": answer,
                "insights": [],
                "evidence": evidence.model_dump(),
                "error_info": {"code": "SQL_CORRECTION_EXHAUSTED", "message": err_msg},
                "warnings": warnings,
                "stage_durations_ms": _record_stage(state, "9_generate_answer", started),
            }

        tool_outputs = state.get("tool_outputs") or {}
        verified_payload = {
            "rows": (state.get("analytical_rows") or [])[:30],
            "total_returned_rows": len(state.get("analytical_rows") or []),
            "truncated": bool(state.get("truncated", False)),
            "anomalies": (state.get("anomalies") or [])[:20],
            "quality_report": tool_outputs.get("get_data_quality"),
            "profile": tool_outputs.get("get_dataset_profile"),
        }
        computed_facts = serialize_computed_summary(
            state.get("analytical_rows") or [],
            columns=state.get("analytical_columns") or [],
            truncated=bool(state.get("truncated", False)),
        )
        sys_prompt, usr_prompt = build_answer_prompts(
            question=state["question"],
            plan_json=json.dumps(plan.model_dump(), ensure_ascii=True),
            verified_results_json=json.dumps(verified_payload, ensure_ascii=True),
            computed_summary_json=json.dumps(computed_facts, ensure_ascii=True) if computed_facts else None,
        )
        llm_res = self._llm.generate_structured(
            system_prompt=sys_prompt,
            user_prompt=usr_prompt,
            schema=GroundedNarrativeOutput,
        )
        assert llm_res.parsed is not None
        narr = llm_res.parsed
        token_usage = _accumulate_usage(token_usage, llm_res.usage)

        resolution = _resolution_from_dict(state.get("metric_resolution"))
        audit = verify_narrative_grounding(
            texts=[narr.answer, *narr.insights],
            verified_payload=verified_payload,
            truncated=bool(state.get("truncated", False)),
        )
        warnings.extend(audit.warnings)

        final_answer = narr.answer
        final_insights = list(narr.insights)
        if audit.should_replace_narrative:
            final_answer, final_insights = build_deterministic_fallback_narrative(
                question=state["question"],
                columns=state.get("analytical_columns") or [],
                rows=state.get("analytical_rows") or [],
                anomalies=state.get("anomalies") or [],
                resolution=resolution,
                quality_report=tool_outputs.get("get_data_quality"),
                profile=tool_outputs.get("get_dataset_profile"),
                truncated=bool(state.get("truncated", False)),
            )

        metric_def = resolution.metric_label if resolution and resolution.metric_label else None
        methodology_text = narr.methodology
        if audit.should_replace_narrative:
            methodology_text = (
                f"{narr.methodology} Narrative summary was deterministically regenerated from verified tool "
                "outputs after strict comparative/numerical grounding validation."
            )
        evidence = AnalyticalEvidence(
            datasets_used=dataset_names,
            columns_used=cols_used,
            filters_applied=plan.filters,
            calculations=plan.aggregations,
            grouping_dimensions=plan.group_by,
            validated_sql=state.get("validated_sql"),
            methodology=methodology_text,
            metric_definition=metric_def,
            truncated=bool(state.get("truncated", False)),
            row_count_analyzed=len(state.get("analytical_rows") or [])
            or (int((tool_outputs.get("detect_anomalies") or {}).get("total_rows_scanned") or 0)),
            assumptions=list(dict.fromkeys([*plan.assumptions, *narr.assumptions])),
            limitations=narr.limitations,
        )
        return {
            "answer": final_answer,
            "insights": final_insights,
            "evidence": evidence.model_dump(),
            "warnings": list(dict.fromkeys(warnings)),
            "follow_up_suggestions": narr.follow_up_suggestions,
            "token_usage": token_usage,
            "stage_durations_ms": _record_stage(state, "9_generate_answer", started),
        }

    def stage_10_update_session_context(self, state: AgentState) -> AgentState:
        started = time.perf_counter()
        stage_timings = _record_stage(state, "10_update_context", started)
        total_ms = round((time.perf_counter() - state["started_perf"]) * 1000)

        status_str = "failed" if state.get("error_info") else "succeeded"
        selected_ds_ids = [d["dataset_id"] for d in (state.get("selected_datasets") or [])]
        resolution = _resolution_from_dict(state.get("metric_resolution"))

        meta = ExecutionMetaSchema(
            provider=self._llm.provider_name,
            model=self._llm.model,
            total_duration_ms=total_ms,
            sql_execution_ms=int(state.get("sql_execution_ms") or 0),
            tool_durations_ms=state.get("tool_durations_ms") or {},
            stage_durations_ms=stage_timings,
            retry_count=int(state.get("sql_retries") or 0),
            validation_failures=int(state.get("validation_failures") or 0),
            token_usage=TokenUsageSchema.model_validate(state.get("token_usage") or {}),
            status=status_str,
            cache_hit=bool(state.get("cache_hit", False)),
            cache_key_prefix=state.get("cache_key_prefix"),
            metric_definition=resolution.metric_label if resolution and resolution.metric_label else None,
        )
        response = ChatAnalysisResponse(
            message_id=state["assistant_message_id"],
            analysis_id=state["analysis_id"],
            session_id=state["session_id"],
            intent=state.get("intent", "business_question"),  # type: ignore[arg-type]
            answer=state.get("answer", ""),
            insights=state.get("insights") or [],
            table_columns=state.get("analytical_columns") or [],
            table_rows=state.get("analytical_rows") or [],
            row_count_total=len(state.get("analytical_rows") or []),
            truncated=bool(state.get("truncated", False)),
            sql=state.get("validated_sql"),
            pandas_code=state.get("pandas_code"),
            charts=state.get("charts") or [],
            anomalies=state.get("anomalies") or [],
            evidence=AnalyticalEvidence.model_validate(state["evidence"]),
            warnings=state.get("warnings") or [],
            follow_up_suggestions=state.get("follow_up_suggestions") or [],
            execution_meta=meta,
        )

        self._conv_repo.save_turn(
            session_id=state["session_id"],
            user_message_id=state["user_message_id"],
            question=state["question"],
            assistant_message_id=state["assistant_message_id"],
            response=response,
            dataset_ids=selected_ds_ids,
            error_code=(state.get("error_info") or {}).get("code"),
        )
        return {
            "stage_durations_ms": stage_timings,
            "final_response": response.model_dump(),
        }


def build_initial_state(
    *,
    request_id: str,
    session_id: str,
    question: str,
    dataset_ids: list[str] | None = None,
    chart_preference: str | None = None,
    previous_analysis_id: str | None = None,
) -> AgentState:
    """Construct clean initial AgentState for a single conversational invocation."""
    return {
        "request_id": request_id,
        "session_id": session_id,
        "analysis_id": generate_id("run", 12),
        "user_message_id": generate_id("msg", 12),
        "assistant_message_id": generate_id("msg", 12),
        "question": question,
        "requested_dataset_ids": dataset_ids,
        "requested_chart_preference": chart_preference,
        "previous_analysis_id": previous_analysis_id,
        "sql_retries": 0,
        "validation_failures": 0,
        "sql_execution_ms": 0,
        "warnings": [],
        "stage_durations_ms": {},
        "tool_durations_ms": {},
        "token_usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        "started_perf": time.perf_counter(),
    }
