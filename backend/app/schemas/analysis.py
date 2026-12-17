"""Pydantic v2 schemas for SQL validation and sandboxed DuckDB analytical execution."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class SqlValidationRequest(BaseModel):
    """SQL validation request payload."""

    sql: str = Field(..., min_length=1, max_length=20_000)


class SqlValidationResponse(BaseModel):
    """SQLGlot AST validation result."""

    valid: bool
    normalized_sql: str | None = None
    referenced_tables: list[str] = Field(default_factory=list)
    applied_limit: int | None = None
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None


class SqlExecuteRequest(BaseModel):
    """SQL execution request payload."""

    sql: str = Field(..., min_length=1, max_length=20_000)


class SqlExecuteResponse(BaseModel):
    """Structured analytical result returned by the sandboxed DuckDB runner."""

    execution_id: str
    validated_sql: str
    columns: list[str]
    column_types: list[str]
    rows: list[dict[str, Any]]
    returned_row_count: int
    truncated: bool
    execution_ms: int
    referenced_datasets: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    cache_hit: bool = False
    cache_key_prefix: str | None = None
