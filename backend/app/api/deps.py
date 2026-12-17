"""FastAPI dependency injection providers and session authorization guards."""

from __future__ import annotations

import secrets

from fastapi import Depends, Header, Request

from app.core.config import Settings
from app.core.exceptions import AppError
from app.core.ids import hash_token, is_valid_session_id, is_valid_session_token
from app.providers.base import BaseLLMProvider
from app.providers.factory import create_llm_provider
from app.repositories.conversation_repo import ConversationRepository
from app.repositories.dashboard_repo import DashboardRepository
from app.repositories.dataset_repo import DatasetRepository
from app.repositories.relationship_repo import RelationshipRepository
from app.repositories.report_repo import ReportRepository
from app.repositories.session_repo import SessionRecord
from app.repositories.sqlite_db import SQLiteDatabase
from app.services.anomaly_detector import AnomalyDetector
from app.services.cache_service import CacheService
from app.services.csv_ingestion import CsvIngestionService
from app.services.dashboard_service import DashboardService
from app.services.duckdb_engine import DuckDBEngine
from app.services.file_store import FileStore
from app.services.forecasting import ForecastingService
from app.services.quality_service import QualityService
from app.services.relationship_detector import RelationshipDetector
from app.services.report_service import ReportService
from app.services.session_service import SessionService
from app.tools.registry import AnalyticalToolRegistry


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_db(request: Request) -> SQLiteDatabase:
    return request.app.state.db


def get_file_store(request: Request) -> FileStore:
    return request.app.state.file_store


def get_session_service(request: Request) -> SessionService:
    return request.app.state.session_service


def get_dataset_repo(request: Request) -> DatasetRepository:
    return request.app.state.dataset_repo


def get_relationship_repo(request: Request) -> RelationshipRepository:
    return request.app.state.relationship_repo


def get_csv_ingestion_service(request: Request) -> CsvIngestionService:
    return request.app.state.csv_ingestion_service


def get_relationship_detector(request: Request) -> RelationshipDetector:
    return request.app.state.relationship_detector


def get_duckdb_engine(request: Request) -> DuckDBEngine:
    return request.app.state.duckdb_engine


def get_conversation_repo(request: Request) -> ConversationRepository:
    return request.app.state.conversation_repo


def get_anomaly_detector(request: Request) -> AnomalyDetector:
    return request.app.state.anomaly_detector


def get_tool_registry(request: Request) -> AnalyticalToolRegistry:
    return request.app.state.tool_registry


def get_cache_service(request: Request) -> CacheService:
    return request.app.state.cache_service


def get_dashboard_repo(request: Request) -> DashboardRepository:
    return request.app.state.dashboard_repo


def get_dashboard_service(request: Request) -> DashboardService:
    return request.app.state.dashboard_service


def get_report_repo(request: Request) -> ReportRepository:
    return request.app.state.report_repo


def get_report_service(request: Request) -> ReportService:
    return request.app.state.report_service


def get_quality_service(request: Request) -> QualityService:
    return request.app.state.quality_service


def get_forecast_service(request: Request) -> ForecastingService:
    return request.app.state.forecast_service


def get_llm_provider(settings: Settings = Depends(get_app_settings)) -> BaseLLMProvider:
    return create_llm_provider(settings)


def verify_session_access(
    session_id: str,
    x_session_id: str | None = Header(default=None, alias="X-Session-ID"),
    x_session_token: str | None = Header(default=None, alias="X-Session-Token"),
    authorization: str | None = Header(default=None, alias="Authorization"),
    service: SessionService = Depends(get_session_service),
    settings: Settings = Depends(get_app_settings),
) -> SessionRecord:
    """Validate session identifier, header credential, and bearer token hash consistency."""
    if not is_valid_session_id(session_id):
        raise AppError(
            status_code=400,
            code="INVALID_SESSION_ID",
            message="Invalid session identifier format.",
        )

    if x_session_id is not None:
        cleaned_header = x_session_id.strip()
        if not is_valid_session_id(cleaned_header):
            raise AppError(
                status_code=401,
                code="INVALID_SESSION_CREDENTIAL",
                message="Malformed session credential header.",
            )
        if not secrets.compare_digest(cleaned_header, session_id):
            raise AppError(
                status_code=403,
                code="SESSION_ACCESS_DENIED",
                message="Cross-session access is forbidden.",
            )

    record = service.get_session(session_id)

    raw_token = x_session_token.strip() if x_session_token else None
    if raw_token is None and authorization and authorization.lower().startswith("bearer "):
        raw_token = authorization[7:].strip()

    if raw_token is not None:
        if not is_valid_session_token(raw_token):
            raise AppError(
                status_code=401,
                code="INVALID_SESSION_CREDENTIAL",
                message="Malformed session authorization token.",
            )
        if not record.token_hash or not secrets.compare_digest(hash_token(raw_token), record.token_hash):
            raise AppError(
                status_code=403,
                code="SESSION_ACCESS_DENIED",
                message="Invalid session authorization token.",
            )
    elif settings.require_session_token and record.token_hash:
        raise AppError(
            status_code=401,
            code="INVALID_SESSION_CREDENTIAL",
            message="Missing X-Session-Token or Bearer authorization header.",
        )

    return record


def require_llm_configured(request: Request) -> Settings:
    """Guard for LLM-dependent endpoints when provider credentials/model are missing."""
    settings: Settings = request.app.state.settings
    status = settings.get_llm_status()
    if not status.configured:
        raise AppError(
            status_code=503,
            code="LLM_PROVIDER_NOT_CONFIGURED",
            message=f"Selected LLM provider '{status.provider}' is not configured.",
            details={"provider": status.provider, "reason": status.reason},
        )
    return settings
