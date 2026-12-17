"""Session-scoped multi-dataset relationship detection and confirmation endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response, status
from starlette.concurrency import run_in_threadpool

from app.api.deps import (
    get_app_settings,
    get_csv_ingestion_service,
    get_dataset_repo,
    get_duckdb_engine,
    get_relationship_detector,
    get_relationship_repo,
    verify_session_access,
)
from app.core.config import Settings
from app.core.exceptions import AppError
from app.repositories.dataset_repo import DatasetRepository
from app.repositories.relationship_repo import RelationshipRepository
from app.repositories.session_repo import SessionRecord
from app.schemas.relationship import (
    RelationshipCreateRequest,
    RelationshipListResponse,
    RelationshipPreviewRequest,
    RelationshipPreviewResponse,
    RelationshipSchema,
)
from app.services.csv_ingestion import CsvIngestionService
from app.services.duckdb_engine import DuckDBEngine
from app.services.relationship_detector import RelationshipDetector

router = APIRouter(prefix="/sessions/{session_id}/relationships", tags=["relationships"])


@router.get("", response_model=RelationshipListResponse, summary="List dataset join relationships")
def list_relationships(
    session: SessionRecord = Depends(verify_session_access),
    rel_repo: RelationshipRepository = Depends(get_relationship_repo),
) -> RelationshipListResponse:
    return RelationshipListResponse(relationships=rel_repo.list_by_session(session.id))


@router.post(
    "/detect",
    response_model=RelationshipListResponse,
    summary="Detect candidate join relationships across session datasets",
)
async def detect_relationships(
    session: SessionRecord = Depends(verify_session_access),
    rel_detector: RelationshipDetector = Depends(get_relationship_detector),
    rel_repo: RelationshipRepository = Depends(get_relationship_repo),
) -> RelationshipListResponse:
    candidates = await run_in_threadpool(rel_detector.detect_for_session, session.id)
    persisted = rel_repo.replace_unconfirmed_for_session(session.id, candidates)
    return RelationshipListResponse(relationships=persisted)


@router.post(
    "",
    response_model=RelationshipSchema,
    status_code=status.HTTP_201_CREATED,
    summary="Create or confirm an explicit join relationship",
)
async def upsert_relationship(
    payload: RelationshipCreateRequest,
    session: SessionRecord = Depends(verify_session_access),
    dataset_repo: DatasetRepository = Depends(get_dataset_repo),
    ingestion: CsvIngestionService = Depends(get_csv_ingestion_service),
    rel_detector: RelationshipDetector = Depends(get_relationship_detector),
    rel_repo: RelationshipRepository = Depends(get_relationship_repo),
) -> RelationshipSchema:
    if payload.left_dataset_id == payload.right_dataset_id:
        raise AppError(
            status_code=400,
            code="INVALID_RELATIONSHIP",
            message="Left and right datasets must be distinct.",
        )

    left_rec = dataset_repo.get(session.id, payload.left_dataset_id)
    right_rec = dataset_repo.get(session.id, payload.right_dataset_id)
    if left_rec is None or right_rec is None:
        raise AppError(
            status_code=404,
            code="DATASET_NOT_FOUND",
            message="Referenced dataset was not found in the active session.",
        )

    left_cols = {c.column_name: c for c in dataset_repo.get_columns(session.id, left_rec.id)}
    right_cols = {c.column_name: c for c in dataset_repo.get_columns(session.id, right_rec.id)}
    left_col = left_cols.get(payload.left_column)
    right_col = right_cols.get(payload.right_column)
    if left_col is None or right_col is None:
        raise AppError(
            status_code=400,
            code="INVALID_RELATIONSHIP",
            message="Specified join column does not exist on the target dataset.",
        )

    def _evaluate() -> RelationshipSchema | None:
        left_df = ingestion.load_typed_dataframe(left_rec)
        right_df = ingestion.load_typed_dataframe(right_rec)
        return rel_detector.evaluate_pair(
            session_id=session.id,
            left_record=left_rec,
            left_col=left_col,
            left_series=left_df[left_col.column_name],
            right_record=right_rec,
            right_col=right_col,
            right_series=right_df[right_col.column_name],
            manual_confirmed=payload.confirmed,
        )

    evaluated = await run_in_threadpool(_evaluate)
    if evaluated is None:
        raise AppError(
            status_code=400,
            code="INCOMPATIBLE_JOIN_COLUMNS",
            message=(
                f"Columns '{left_col.column_name}' ({left_col.logical_type}) and "
                f"'{right_col.column_name}' ({right_col.logical_type}) have incompatible types or "
                "zero overlap."
            ),
        )
    return rel_repo.upsert(evaluated)


@router.delete(
    "/{relationship_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a session relationship",
)
def delete_relationship(
    relationship_id: str,
    session: SessionRecord = Depends(verify_session_access),
    rel_repo: RelationshipRepository = Depends(get_relationship_repo),
) -> Response:
    if not rel_repo.delete(session.id, relationship_id):
        raise AppError(
            status_code=404,
            code="RELATIONSHIP_NOT_FOUND",
            message=f"Relationship '{relationship_id}' was not found in this session.",
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{relationship_id}/preview",
    response_model=RelationshipPreviewResponse,
    summary="Execute bounded read-only join preview and coverage check",
)
async def preview_relationship(
    relationship_id: str,
    payload: RelationshipPreviewRequest | None = None,
    session: SessionRecord = Depends(verify_session_access),
    settings: Settings = Depends(get_app_settings),
    rel_repo: RelationshipRepository = Depends(get_relationship_repo),
    rel_detector: RelationshipDetector = Depends(get_relationship_detector),
    duckdb_engine: DuckDBEngine = Depends(get_duckdb_engine),
) -> RelationshipPreviewResponse:
    rel = rel_repo.get(session.id, relationship_id)
    if rel is None:
        raise AppError(
            status_code=404,
            code="RELATIONSHIP_NOT_FOUND",
            message=f"Relationship '{relationship_id}' was not found in this session.",
        )
    req_limit = payload.limit if payload is not None else settings.max_join_preview_rows
    bounded_limit = min(req_limit, settings.max_join_preview_rows)
    return await run_in_threadpool(
        rel_detector.preview_join,
        session_id=session.id,
        rel=rel,
        duckdb_engine=duckdb_engine,
        limit=bounded_limit,
    )
