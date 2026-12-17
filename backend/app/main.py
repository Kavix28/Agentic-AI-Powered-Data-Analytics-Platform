"""FastAPI application factory, lifespan management, middleware, and error handlers."""

from __future__ import annotations

import logging
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.v1.router import api_v1_router
from app.core.config import Settings, get_settings
from app.core.exceptions import AppError
from app.core.ids import generate_id
from app.core.logging import configure_logging, request_id_ctx
from app.repositories.conversation_repo import ConversationRepository
from app.repositories.dashboard_repo import DashboardRepository
from app.repositories.dataset_repo import DatasetRepository
from app.repositories.relationship_repo import RelationshipRepository
from app.repositories.report_repo import ReportRepository
from app.repositories.session_repo import SessionRepository
from app.repositories.sqlite_db import SQLiteDatabase
from app.schemas.common import ErrorDetail, ErrorResponse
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

logger = logging.getLogger(__name__)
_SAFE_REQ_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def _resolve_request_id(request: Request) -> str:
    existing = getattr(request.state, "request_id", None)
    if existing:
        return str(existing)
    incoming = request.headers.get("X-Request-ID", "").strip()
    if incoming and _SAFE_REQ_ID_RE.match(incoming):
        return incoming
    return generate_id("req", hex_length=12)


def _error_json_response(
    *,
    status_code: int,
    code: str,
    message: str,
    details: dict | None = None,
    request_id: str | None = None,
) -> JSONResponse:
    payload = ErrorResponse(
        error=ErrorDetail(
            code=code,
            message=message,
            details=details or {},
            request_id=request_id,
        )
    )
    headers = {"X-Request-ID": request_id} if request_id else None
    return JSONResponse(status_code=status_code, content=payload.model_dump(), headers=headers)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure a DataLens AI FastAPI application instance."""
    resolved_settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        configure_logging(resolved_settings.log_level)
        db = SQLiteDatabase(resolved_settings.database_path)
        schema_version = db.initialize()
        file_store = FileStore(resolved_settings.upload_dir)
        session_repo = SessionRepository(db)
        session_service = SessionService(session_repo, file_store, resolved_settings)
        dataset_repo = DatasetRepository(db)
        relationship_repo = RelationshipRepository(db)
        csv_ingestion_service = CsvIngestionService(dataset_repo, file_store, resolved_settings)
        relationship_detector = RelationshipDetector(dataset_repo, csv_ingestion_service)
        cache_service = CacheService(db, resolved_settings)
        duckdb_engine = DuckDBEngine(
            dataset_repo,
            csv_ingestion_service,
            resolved_settings,
            cache_service=cache_service,
            relationship_repo=relationship_repo,
        )
        conversation_repo = ConversationRepository(db)
        anomaly_detector = AnomalyDetector(dataset_repo, csv_ingestion_service)
        dashboard_repo = DashboardRepository(db)
        dashboard_service = DashboardService(
            dataset_repo=dataset_repo,
            dashboard_repo=dashboard_repo,
            conversation_repo=conversation_repo,
            duckdb_engine=duckdb_engine,
            settings=resolved_settings,
        )
        report_repo = ReportRepository(db)
        report_service = ReportService(
            dataset_repo=dataset_repo,
            conv_repo=conversation_repo,
            dashboard_repo=dashboard_repo,
            report_repo=report_repo,
            anomaly_detector=anomaly_detector,
            file_store=file_store,
            settings=resolved_settings,
        )
        quality_service = QualityService(
            dataset_repo=dataset_repo,
            relationship_repo=relationship_repo,
            ingestion_service=csv_ingestion_service,
        )
        forecast_service = ForecastingService(
            dataset_repo=dataset_repo,
            ingestion_service=csv_ingestion_service,
            settings=resolved_settings,
        )
        tool_registry = AnalyticalToolRegistry(
            dataset_repo=dataset_repo,
            relationship_repo=relationship_repo,
            conversation_repo=conversation_repo,
            duckdb_engine=duckdb_engine,
            anomaly_detector=anomaly_detector,
        )
        purged = session_service.purge_expired_sessions()

        application.state.settings = resolved_settings
        application.state.db = db
        application.state.file_store = file_store
        application.state.session_service = session_service
        application.state.dataset_repo = dataset_repo
        application.state.relationship_repo = relationship_repo
        application.state.csv_ingestion_service = csv_ingestion_service
        application.state.relationship_detector = relationship_detector
        application.state.cache_service = cache_service
        application.state.duckdb_engine = duckdb_engine
        application.state.conversation_repo = conversation_repo
        application.state.anomaly_detector = anomaly_detector
        application.state.dashboard_repo = dashboard_repo
        application.state.dashboard_service = dashboard_service
        application.state.report_repo = report_repo
        application.state.report_service = report_service
        application.state.quality_service = quality_service
        application.state.forecast_service = forecast_service
        application.state.tool_registry = tool_registry

        llm_status = resolved_settings.get_llm_status()
        logger.info(
            "Application startup complete",
            extra={
                "app_name": resolved_settings.app_name,
                "environment": resolved_settings.app_env,
                "schema_version": schema_version,
                "llm_provider": llm_status.provider,
                "llm_configured": llm_status.configured,
                "purged_expired_sessions": purged,
            },
        )
        try:
            yield
        finally:
            logger.info("Application shutdown initiated")
            db.close()

    app = FastAPI(
        title=resolved_settings.app_name,
        version=resolved_settings.app_version,
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-Request-ID", "X-Session-ID", "X-Session-Token", "Authorization"],
        expose_headers=["X-Request-ID"],
    )

    @app.middleware("http")
    async def request_context_middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        req_id = _resolve_request_id(request)
        request.state.request_id = req_id
        token = request_id_ctx.set(req_id)
        started = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            response.headers["X-Request-ID"] = req_id
            return response
        finally:
            duration_ms = round((time.perf_counter() - started) * 1000, 2)
            logger.info(
                "HTTP request processed",
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": status_code,
                    "duration_ms": duration_ms,
                },
            )
            request_id_ctx.reset(token)

    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        req_id = _resolve_request_id(request)
        logger.warning(
            "Application error raised",
            extra={"error_code": exc.code, "status_code": exc.status_code, "path": request.url.path},
        )
        return _error_json_response(
            status_code=exc.status_code,
            code=exc.code,
            message=exc.message,
            details=exc.details,
            request_id=req_id,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        req_id = _resolve_request_id(request)
        return _error_json_response(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Request validation failed.",
            details={"errors": [{"loc": list(err["loc"]), "msg": err["msg"]} for err in exc.errors()]},
            request_id=req_id,
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        req_id = _resolve_request_id(request)
        return _error_json_response(
            status_code=exc.status_code,
            code="HTTP_ERROR",
            message=str(exc.detail),
            request_id=req_id,
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        req_id = _resolve_request_id(request)
        logger.exception("Unhandled server exception", extra={"path": request.url.path})
        return _error_json_response(
            status_code=500,
            code="INTERNAL_ERROR",
            message="An unexpected internal error occurred.",
            request_id=req_id,
        )

    app.include_router(api_v1_router)
    return app


app = create_app()
