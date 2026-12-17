"""Session-scoped SQLGlot validation and sandboxed DuckDB execution endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from starlette.concurrency import run_in_threadpool

from app.api.deps import (
    get_app_settings,
    get_cache_service,
    get_dataset_repo,
    get_duckdb_engine,
    verify_session_access,
)
from app.core.config import Settings
from app.core.exceptions import AppError
from app.repositories.dataset_repo import DatasetRepository
from app.repositories.session_repo import SessionRecord
from app.schemas.analysis import (
    SqlExecuteRequest,
    SqlExecuteResponse,
    SqlValidationRequest,
    SqlValidationResponse,
)
from app.services.cache_service import CacheService
from app.services.duckdb_engine import DuckDBEngine
from app.services.sql_validator import validate_readonly_sql

router = APIRouter(prefix="/sessions/{session_id}/analysis", tags=["analysis"])


@router.post(
    "/sql/validate",
    response_model=SqlValidationResponse,
    summary="Validate read-only SQL against active session schema using SQLGlot",
)
def validate_sql(
    payload: SqlValidationRequest,
    session: SessionRecord = Depends(verify_session_access),
    settings: Settings = Depends(get_app_settings),
    dataset_repo: DatasetRepository = Depends(get_dataset_repo),
) -> SqlValidationResponse:
    tables = dataset_repo.list_table_names(session.id)
    try:
        res = validate_readonly_sql(
            payload.sql,
            authorized_tables=tables,
            max_query_rows=settings.max_query_rows,
        )
        return SqlValidationResponse(
            valid=True,
            normalized_sql=res.normalized_sql,
            referenced_tables=res.referenced_tables,
            applied_limit=res.applied_limit,
            warnings=res.warnings,
        )
    except AppError as exc:
        return SqlValidationResponse(valid=False, error=exc.message)


@router.post(
    "/sql/execute",
    response_model=SqlExecuteResponse,
    summary="Validate and execute read-only analytical SQL inside locked-down DuckDB",
)
async def execute_sql(
    payload: SqlExecuteRequest,
    session: SessionRecord = Depends(verify_session_access),
    engine: DuckDBEngine = Depends(get_duckdb_engine),
) -> SqlExecuteResponse:
    return await run_in_threadpool(engine.execute_query, session.id, payload.sql)


@router.get(
    "/cache/stats",
    summary="Inspect session-scoped analytical query cache metrics",
)
def get_cache_stats(
    session: SessionRecord = Depends(verify_session_access),
    cache: CacheService = Depends(get_cache_service),
) -> dict[str, int]:
    st = cache.stats(session.id)
    return {
        "session_entries": st.session_entries,
        "session_bytes": st.session_bytes,
        "hits": st.hits,
        "misses": st.misses,
    }


@router.delete(
    "/cache",
    summary="Invalidate all cached query results and dashboards for this session",
)
def invalidate_cache(
    session: SessionRecord = Depends(verify_session_access),
    cache: CacheService = Depends(get_cache_service),
) -> dict[str, int]:
    removed = cache.invalidate_session(session.id)
    return {"invalidated_entries": removed}
