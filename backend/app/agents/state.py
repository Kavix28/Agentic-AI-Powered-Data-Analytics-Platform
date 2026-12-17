"""Typed LangGraph AgentState definition for the bounded 10-stage workflow."""

from __future__ import annotations

from typing import Any, TypedDict


class AgentState(TypedDict, total=False):
    """Mutable graph state passed across bounded LangGraph nodes."""

    # Request & session metadata (never leaked in raw prompt text)
    request_id: str
    session_id: str
    analysis_id: str
    user_message_id: str
    assistant_message_id: str
    question: str
    requested_dataset_ids: list[str] | None
    requested_chart_preference: str | None
    previous_analysis_id: str | None

    # Context & schemas
    recent_history: list[dict[str, str]]
    previous_sql_run: dict[str, Any] | None
    all_datasets: list[dict[str, Any]]
    selected_datasets: list[dict[str, Any]]
    columns_by_dataset: dict[str, list[dict[str, Any]]]
    relationships: list[dict[str, Any]]
    schema_context_json: str

    # Planning & routing
    intent: str
    plan: dict[str, Any]
    metric_resolution: dict[str, Any]
    selected_tools: list[str]
    route_action: str

    # SQL generation & bounded retries
    generated_sql: str | None
    validated_sql: str | None
    sql_error: str | None
    sql_retries: int
    validation_failures: int
    sql_execution_ms: int
    cache_hit: bool
    cache_key_prefix: str | None
    pandas_code: str | None

    # Tool outputs & verified results
    tool_outputs: dict[str, Any]
    analytical_columns: list[str]
    analytical_rows: list[dict[str, Any]]
    truncated: bool
    charts: list[dict[str, Any]]
    anomalies: list[dict[str, Any]]

    # Grounded narrative & evidence
    answer: str
    insights: list[str]
    evidence: dict[str, Any]
    warnings: list[str]
    follow_up_suggestions: list[str]
    error_info: dict[str, Any] | None

    # Observability
    stage_durations_ms: dict[str, int]
    tool_durations_ms: dict[str, int]
    token_usage: dict[str, int]
    started_perf: float
    final_response: dict[str, Any]
