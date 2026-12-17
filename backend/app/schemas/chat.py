"""Pydantic v2 schemas for analytical planning, conversational chat, memory, and evidence."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.anomaly import AnomalyFinding
from app.schemas.chart import ChartType, PlotlyChartSpec

AnalyticalIntent = Literal[
    "dataset_summary",
    "business_question",
    "aggregation",
    "ranking",
    "comparison",
    "time_series",
    "visualization",
    "anomaly_detection",
    "data_quality",
    "sql_generation",
    "pandas_generation",
    "multi_dataset_analysis",
    "contextual_follow_up",
    "clarification_needed",
    "out_of_scope",
]


class AnalyticalPlan(BaseModel):
    """Structured plan generated before tool or SQL execution."""

    intent: AnalyticalIntent
    objective: str
    selected_dataset_ids: list[str] = Field(default_factory=list)
    relevant_columns: list[str] = Field(default_factory=list)
    filters: list[str] = Field(default_factory=list)
    group_by: list[str] = Field(default_factory=list)
    aggregations: list[str] = Field(default_factory=list)
    sort_by: str | None = None
    sort_direction: Literal["asc", "desc"] = "desc"
    limit: int = Field(default=20, ge=1, le=1000)
    required_tools: list[str] = Field(default_factory=list)
    chart_preference: ChartType | Literal["auto", "none"] = "auto"
    assumptions: list[str] = Field(default_factory=list)
    needs_clarification: bool = False
    clarification_question: str | None = None


class SQLGenerationOutput(BaseModel):
    """Structured LLM output for Stage 5 SQL generation."""

    sql: str = Field(..., min_length=1, max_length=15_000)
    rationale: str = ""
    assumptions: list[str] = Field(default_factory=list)


class GroundedNarrativeOutput(BaseModel):
    """Structured LLM output for Stage 9 grounded answer interpretation."""

    answer: str
    insights: list[str] = Field(default_factory=list)
    methodology: str
    assumptions: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    follow_up_suggestions: list[str] = Field(default_factory=list)


class AnalyticalEvidence(BaseModel):
    """Transparent, non-chain-of-thought analytical methodology and provenance."""

    datasets_used: list[str] = Field(default_factory=list)
    columns_used: list[str] = Field(default_factory=list)
    filters_applied: list[str] = Field(default_factory=list)
    calculations: list[str] = Field(default_factory=list)
    grouping_dimensions: list[str] = Field(default_factory=list)
    validated_sql: str | None = None
    methodology: str
    metric_definition: str | None = None
    truncated: bool = False
    row_count_analyzed: int = 0
    assumptions: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class TokenUsageSchema(BaseModel):
    """Provider token usage metrics when reported."""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


class ExecutionMetaSchema(BaseModel):
    """Observability metadata for a completed or failed analysis run."""

    provider: str
    model: str | None = None
    total_duration_ms: int = 0
    sql_execution_ms: int = 0
    tool_durations_ms: dict[str, int] = Field(default_factory=dict)
    stage_durations_ms: dict[str, int] = Field(default_factory=dict)
    retry_count: int = 0
    validation_failures: int = 0
    token_usage: TokenUsageSchema = Field(default_factory=TokenUsageSchema)
    status: str = "succeeded"
    cache_hit: bool = False
    cache_key_prefix: str | None = None
    metric_definition: str | None = None


class ChatRequest(BaseModel):
    """Natural language analytical query request."""

    question: str = Field(..., min_length=1, max_length=2000)
    dataset_ids: list[str] | None = None
    chart_preference: ChartType | Literal["auto", "none"] | None = None
    previous_analysis_id: str | None = None


class ChatAnalysisResponse(BaseModel):
    """Complete grounded conversational analytical response."""

    message_id: str
    analysis_id: str
    session_id: str
    intent: AnalyticalIntent
    answer: str
    insights: list[str] = Field(default_factory=list)
    table_columns: list[str] = Field(default_factory=list)
    table_rows: list[dict[str, Any]] = Field(default_factory=list)
    row_count_total: int = 0
    truncated: bool = False
    sql: str | None = None
    pandas_code: str | None = None
    charts: list[PlotlyChartSpec] = Field(default_factory=list)
    anomalies: list[AnomalyFinding] = Field(default_factory=list)
    evidence: AnalyticalEvidence
    warnings: list[str] = Field(default_factory=list)
    follow_up_suggestions: list[str] = Field(default_factory=list)
    execution_meta: ExecutionMetaSchema
    invalidated: bool = False


class MessageItem(BaseModel):
    """Single persisted conversation message."""

    message_id: str
    session_id: str
    role: Literal["user", "assistant"]
    content: str
    analysis_id: str | None = None
    response: ChatAnalysisResponse | None = None
    created_at: str


class MessageListResponse(BaseModel):
    """Paginated conversation history response."""

    messages: list[MessageItem] = Field(default_factory=list)
    total: int
    limit: int
    offset: int


class ProviderStatusResponse(BaseModel):
    """Non-sensitive LLM provider configuration and live availability status."""

    provider: str
    model: str | None = None
    configured: bool
    available: bool
    reason: str | None = None
    privacy_mode: str
