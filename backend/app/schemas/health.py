"""Health and readiness check response schemas."""

from __future__ import annotations

from pydantic import BaseModel


class HealthResponse(BaseModel):
    """Liveness and non-sensitive configuration status."""

    status: str
    app_name: str
    environment: str
    version: str
    llm_provider: str
    llm_model: str | None = None
    llm_configured: bool
    llm_status_reason: str | None = None
    sqlite_ok: bool
    schema_version: int
    max_upload_size_mb: int = 25
    max_files_per_session: int = 10


class ReadinessResponse(BaseModel):
    """Readiness probe status verifying storage and schema availability."""

    status: str
    sqlite_ok: bool
    schema_version: int
    max_upload_size_mb: int = 25
    max_files_per_session: int = 10
    upload_dir_writable: bool
