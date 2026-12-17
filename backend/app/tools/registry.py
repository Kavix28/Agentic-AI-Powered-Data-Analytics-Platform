"""Typed, allowlisted, session-scoped analytical tool registry."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field

from app.core.exceptions import AppError
from app.repositories.conversation_repo import ConversationRepository
from app.repositories.dataset_repo import DatasetRepository
from app.repositories.relationship_repo import RelationshipRepository
from app.schemas.anomaly import AnomalyDetectRequest, AnomalyMethod
from app.schemas.chart import ChartType
from app.services.anomaly_detector import AnomalyDetector
from app.services.chart_builder import build_chart_spec
from app.services.duckdb_engine import DuckDBEngine
from app.services.pandas_generator import generate_pandas_reference

ALLOWLISTED_TOOLS = frozenset(
    {
        "list_datasets",
        "get_dataset_schema",
        "get_dataset_profile",
        "get_data_quality",
        "get_dataset_relationships",
        "execute_sql",
        "generate_chart",
        "detect_anomalies",
        "generate_pandas_reference",
        "retrieve_conversation_context",
    }
)


class DatasetIdInput(BaseModel):
    dataset_id: str


class EmptyInput(BaseModel):
    pass


class ExecuteSqlInput(BaseModel):
    sql: str = Field(..., min_length=1, max_length=20_000)


class GenerateChartInput(BaseModel):
    chart_type: ChartType | str
    columns: list[str]
    rows: list[dict[str, Any]]
    title: str
    x_column: str | None = None
    y_column: str | None = None


class DetectAnomaliesToolInput(BaseModel):
    dataset_id: str
    columns: list[str] | None = None
    method: AnomalyMethod = "auto"


class PandasRefInput(BaseModel):
    sql: str


@dataclass(frozen=True, slots=True)
class ToolSpec:
    """Registered analytical tool metadata and callable."""

    name: str
    description: str
    input_schema: type[BaseModel]
    handler: Callable[[str, BaseModel], Any]


class AnalyticalToolRegistry:
    """Bounded, session-scoped registry permitting only safe analytical tools."""

    def __init__(
        self,
        *,
        dataset_repo: DatasetRepository,
        relationship_repo: RelationshipRepository,
        conversation_repo: ConversationRepository,
        duckdb_engine: DuckDBEngine,
        anomaly_detector: AnomalyDetector,
    ) -> None:
        self._dataset_repo = dataset_repo
        self._rel_repo = relationship_repo
        self._conv_repo = conversation_repo
        self._duckdb = duckdb_engine
        self._anomaly = anomaly_detector

        self._tools: dict[str, ToolSpec] = {
            "list_datasets": ToolSpec(
                name="list_datasets",
                description="List uploaded datasets belonging to the active session.",
                input_schema=EmptyInput,
                handler=lambda sid, _: [
                    dataset_repo.to_summary(r, dataset_repo.get_columns(sid, r.id)).model_dump()
                    for r in dataset_repo.list_by_session(sid)
                ],
            ),
            "get_dataset_schema": ToolSpec(
                name="get_dataset_schema",
                description="Return inferred column schemas for a dataset in the active session.",
                input_schema=DatasetIdInput,
                handler=self._get_schema,
            ),
            "get_dataset_profile": ToolSpec(
                name="get_dataset_profile",
                description="Return descriptive statistics profile for a dataset.",
                input_schema=DatasetIdInput,
                handler=self._get_profile,
            ),
            "get_data_quality": ToolSpec(
                name="get_data_quality",
                description="Return deterministic data quality checks and score.",
                input_schema=DatasetIdInput,
                handler=self._get_quality,
            ),
            "get_dataset_relationships": ToolSpec(
                name="get_dataset_relationships",
                description="List candidate and confirmed join relationships for the active session.",
                input_schema=EmptyInput,
                handler=lambda sid, _: [r.model_dump() for r in relationship_repo.list_by_session(sid)],
            ),
            "execute_sql": ToolSpec(
                name="execute_sql",
                description="Validate SQL with SQLGlot and execute inside locked-down DuckDB.",
                input_schema=ExecuteSqlInput,
                handler=lambda sid, inp: duckdb_engine.execute_query(sid, inp.sql).model_dump(),  # type: ignore[attr-defined]
            ),
            "generate_chart": ToolSpec(
                name="generate_chart",
                description="Build a JSON-safe Plotly chart specification from verified query rows.",
                input_schema=GenerateChartInput,
                handler=lambda _, inp: build_chart_spec(
                    chart_type=inp.chart_type,  # type: ignore[attr-defined]
                    columns=inp.columns,  # type: ignore[attr-defined]
                    rows=inp.rows,  # type: ignore[attr-defined]
                    title=inp.title,  # type: ignore[attr-defined]
                    x_column=inp.x_column,  # type: ignore[attr-defined]
                    y_column=inp.y_column,  # type: ignore[attr-defined]
                ).model_dump(),
            ),
            "detect_anomalies": ToolSpec(
                name="detect_anomalies",
                description="Run deterministic statistical anomaly detection (IQR, MAD, Isolation Forest).",
                input_schema=DetectAnomaliesToolInput,
                handler=lambda sid, inp: anomaly_detector.detect(
                    sid,
                    AnomalyDetectRequest(
                        dataset_id=inp.dataset_id,  # type: ignore[attr-defined]
                        columns=inp.columns,  # type: ignore[attr-defined]
                        method=inp.method,  # type: ignore[attr-defined]
                    ),
                ).model_dump(),
            ),
            "generate_pandas_reference": ToolSpec(
                name="generate_pandas_reference",
                description="Generate non-executed Pandas reference code from validated SQL.",
                input_schema=PandasRefInput,
                handler=lambda _, inp: generate_pandas_reference(inp.sql),  # type: ignore[attr-defined]
            ),
            "retrieve_conversation_context": ToolSpec(
                name="retrieve_conversation_context",
                description="Retrieve recent session messages and latest validated SQL run.",
                input_schema=EmptyInput,
                handler=self._get_context,
            ),
        }

    def list_tool_names(self) -> list[str]:
        return sorted(self._tools.keys())

    def invoke(
        self,
        tool_name: str,
        session_id: str,
        raw_input: dict[str, Any] | None = None,
    ) -> tuple[Any, int]:
        """Validate tool name and input schema, enforce session scope, and track duration."""
        if tool_name not in ALLOWLISTED_TOOLS or tool_name not in self._tools:
            raise AppError(
                status_code=403,
                code="TOOL_NOT_ALLOWED",
                message=f"Tool '{tool_name}' is not permitted by the agent tool registry.",
            )
        spec = self._tools[tool_name]
        validated = spec.input_schema.model_validate(raw_input or {})
        started = time.perf_counter()
        result = spec.handler(session_id, validated)
        elapsed_ms = round((time.perf_counter() - started) * 1000)
        return result, elapsed_ms

    def _get_schema(self, session_id: str, inp: BaseModel) -> list[dict[str, Any]]:
        ds_id = inp.dataset_id  # type: ignore[attr-defined]
        rec = self._dataset_repo.get(session_id, ds_id)
        if rec is None:
            raise AppError(status_code=404, code="DATASET_NOT_FOUND", message=f"Dataset '{ds_id}' not found.")
        return [c.model_dump() for c in self._dataset_repo.get_columns(session_id, ds_id)]

    def _get_profile(self, session_id: str, inp: BaseModel) -> dict[str, Any]:
        ds_id = inp.dataset_id  # type: ignore[attr-defined]
        rec = self._dataset_repo.get(session_id, ds_id)
        if rec is None:
            raise AppError(status_code=404, code="DATASET_NOT_FOUND", message=f"Dataset '{ds_id}' not found.")
        return self._dataset_repo.parse_profile(rec).model_dump()

    def _get_quality(self, session_id: str, inp: BaseModel) -> dict[str, Any]:
        ds_id = inp.dataset_id  # type: ignore[attr-defined]
        rec = self._dataset_repo.get(session_id, ds_id)
        if rec is None:
            raise AppError(status_code=404, code="DATASET_NOT_FOUND", message=f"Dataset '{ds_id}' not found.")
        return self._dataset_repo.parse_quality_report(rec).model_dump()

    def _get_context(self, session_id: str, _: BaseModel) -> dict[str, Any]:
        latest_sql = self._conv_repo.get_latest_sql_run(session_id)
        latest_payload = latest_sql.response.model_dump() if latest_sql and latest_sql.response else None
        return {
            "recent_messages": self._conv_repo.get_recent_context(session_id),
            "latest_sql_run": latest_payload,
        }
