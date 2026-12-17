"""Pydantic v2 schemas for multi-dataset join relationship detection and persistence."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

RelationshipCardinality = Literal["one_to_one", "one_to_many", "many_to_one", "many_to_many"]


class RelationshipSchema(BaseModel):
    """Candidate or confirmed join relationship between two datasets in a session."""

    relationship_id: str
    session_id: str
    left_dataset_id: str
    left_table: str
    left_column: str
    right_dataset_id: str
    right_table: str
    right_column: str
    cardinality: RelationshipCardinality
    match_ratio: float
    confidence_score: float
    confirmed: bool
    evidence: list[str] = Field(default_factory=list)
    join_risks: list[str] = Field(default_factory=list)
    created_at: str


class RelationshipCreateRequest(BaseModel):
    """Create or explicitly confirm a join relationship."""

    left_dataset_id: str
    left_column: str
    right_dataset_id: str
    right_column: str
    confirmed: bool = True


class RelationshipListResponse(BaseModel):
    """List of relationships belonging to the active session."""

    relationships: list[RelationshipSchema]


class RelationshipPreviewRequest(BaseModel):
    """Bounded read-only join preview request parameters."""

    limit: int = Field(default=25, ge=1, le=200)


class RelationshipPreviewResponse(BaseModel):
    """Bounded join coverage statistics, multiplication risks, and preview rows."""

    relationship_id: str
    left_table: str
    left_column: str
    right_table: str
    right_column: str
    cardinality: RelationshipCardinality
    confirmed: bool
    left_total_rows: int
    right_total_rows: int
    matched_joined_rows: int
    unmatched_left_keys: int
    unmatched_right_keys: int
    duplicate_left_keys: int
    duplicate_right_keys: int
    row_multiplication_factor: float
    aggregation_inflation_warning: str | None = None
    validated_sql: str
    columns: list[str] = Field(default_factory=list)
    rows: list[dict[str, Any]] = Field(default_factory=list)
    truncated: bool = False
