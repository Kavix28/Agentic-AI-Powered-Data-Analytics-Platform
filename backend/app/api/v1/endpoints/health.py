"""Health and readiness check endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response, status

from app.api.deps import get_app_settings, get_db, get_file_store
from app.core.config import Settings
from app.repositories.sqlite_db import SQLiteDatabase
from app.schemas.health import HealthResponse, ReadinessResponse
from app.services.file_store import FileStore

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse, summary="Service health and configuration status")
def get_health(
    settings: Settings = Depends(get_app_settings),
    db: SQLiteDatabase = Depends(get_db),
) -> HealthResponse:
    """Return service health, database status, and non-sensitive LLM status."""
    sqlite_ok = db.ping()
    schema_version = db.get_schema_version() if sqlite_ok else 0
    llm_status = settings.get_llm_status()

    return HealthResponse(
        status="ok" if sqlite_ok else "degraded",
        app_name=settings.app_name,
        environment=settings.app_env,
        version=settings.app_version,
        llm_provider=llm_status.provider,
        llm_model=llm_status.model,
        llm_configured=llm_status.configured,
        llm_status_reason=llm_status.reason,
        sqlite_ok=sqlite_ok,
        schema_version=schema_version,
        max_upload_size_mb=settings.max_upload_size_mb,
        max_files_per_session=settings.max_files_per_session,
    )


@router.get("/ready", response_model=ReadinessResponse, summary="Service readiness probe")
def get_readiness(
    response: Response,
    db: SQLiteDatabase = Depends(get_db),
    file_store: FileStore = Depends(get_file_store),
) -> ReadinessResponse:
    """Verify SQLite schema availability and writable upload storage."""
    sqlite_ok = db.ping()
    schema_version = db.get_schema_version() if sqlite_ok else 0
    upload_dir_writable = file_store.is_writable()
    ready = sqlite_ok and schema_version >= 1 and upload_dir_writable

    if not ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return ReadinessResponse(
        status="ready" if ready else "not_ready",
        sqlite_ok=sqlite_ok,
        schema_version=schema_version,
        upload_dir_writable=upload_dir_writable,
    )
