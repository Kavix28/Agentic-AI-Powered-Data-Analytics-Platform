"""Session-scoped automatic dashboard generation, refresh, filtering, and retrieval endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response, status
from starlette.concurrency import run_in_threadpool

from app.api.deps import get_dashboard_repo, get_dashboard_service, verify_session_access
from app.core.exceptions import AppError
from app.repositories.dashboard_repo import DashboardRepository
from app.repositories.session_repo import SessionRecord
from app.schemas.dashboard import (
    DashboardGenerateRequest,
    DashboardListResponse,
    DashboardRefreshRequest,
    DashboardResponse,
    DashboardWidget,
)
from app.services.dashboard_service import DashboardService

router = APIRouter(prefix="/sessions/{session_id}/dashboards", tags=["dashboards"])


@router.post(
    "/generate",
    response_model=DashboardResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Generate a schema-aware KPI and chart dashboard for active session datasets",
)
async def generate_dashboard(
    payload: DashboardGenerateRequest | None = None,
    session: SessionRecord = Depends(verify_session_access),
    service: DashboardService = Depends(get_dashboard_service),
) -> DashboardResponse:
    req = payload or DashboardGenerateRequest()
    return await run_in_threadpool(service.generate, session.id, req)


@router.get(
    "",
    response_model=DashboardListResponse,
    summary="List saved automatic dashboards for the active session",
)
def list_dashboards(
    session: SessionRecord = Depends(verify_session_access),
    repo: DashboardRepository = Depends(get_dashboard_repo),
) -> DashboardListResponse:
    return DashboardListResponse(dashboards=repo.list_by_session(session.id))


@router.get(
    "/{dashboard_id}",
    response_model=DashboardResponse,
    summary="Retrieve a saved dashboard snapshot by ID",
)
def get_dashboard(
    dashboard_id: str,
    session: SessionRecord = Depends(verify_session_access),
    repo: DashboardRepository = Depends(get_dashboard_repo),
) -> DashboardResponse:
    dash = repo.get(session.id, dashboard_id)
    if dash is None:
        raise AppError(
            status_code=404,
            code="DASHBOARD_NOT_FOUND",
            message=f"Dashboard '{dashboard_id}' was not found in this session.",
        )
    return dash


@router.post(
    "/{dashboard_id}/refresh",
    response_model=DashboardResponse,
    summary="Refresh and optionally re-filter an existing dashboard",
)
async def refresh_dashboard(
    dashboard_id: str,
    payload: DashboardRefreshRequest | None = None,
    session: SessionRecord = Depends(verify_session_access),
    service: DashboardService = Depends(get_dashboard_service),
) -> DashboardResponse:
    filters = payload.filters if payload is not None else None
    return await run_in_threadpool(service.refresh, session.id, dashboard_id, filters)


@router.get(
    "/{dashboard_id}/widgets/{widget_id}",
    response_model=DashboardWidget,
    summary="Retrieve a single dashboard widget with its validated SQL and methodology",
)
def get_dashboard_widget(
    dashboard_id: str,
    widget_id: str,
    session: SessionRecord = Depends(verify_session_access),
    repo: DashboardRepository = Depends(get_dashboard_repo),
) -> DashboardWidget:
    dash = repo.get(session.id, dashboard_id)
    if dash is None:
        raise AppError(
            status_code=404,
            code="DASHBOARD_NOT_FOUND",
            message=f"Dashboard '{dashboard_id}' was not found in this session.",
        )
    widget = next((w for w in dash.widgets if w.widget_id == widget_id), None)
    if widget is None:
        raise AppError(
            status_code=404,
            code="WIDGET_NOT_FOUND",
            message=f"Widget '{widget_id}' was not found in dashboard '{dashboard_id}'.",
        )
    return widget


@router.delete(
    "/{dashboard_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a saved session dashboard",
)
def delete_dashboard(
    dashboard_id: str,
    session: SessionRecord = Depends(verify_session_access),
    repo: DashboardRepository = Depends(get_dashboard_repo),
) -> Response:
    if not repo.delete(session.id, dashboard_id):
        raise AppError(
            status_code=404,
            code="DASHBOARD_NOT_FOUND",
            message=f"Dashboard '{dashboard_id}' was not found in this session.",
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
