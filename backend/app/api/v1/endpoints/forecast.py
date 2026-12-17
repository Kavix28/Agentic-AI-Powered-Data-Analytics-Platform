"""Session-scoped deterministic statistical time-series forecasting endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from starlette.concurrency import run_in_threadpool

from app.api.deps import get_forecast_service, verify_session_access
from app.repositories.session_repo import SessionRecord
from app.schemas.forecast import ForecastRequest, ForecastResponse
from app.services.forecasting import ForecastingService

router = APIRouter(prefix="/sessions/{session_id}/forecast", tags=["forecast"])


@router.post(
    "",
    response_model=ForecastResponse,
    summary="Generate deterministic statistical forecast with chronological holdout metrics",
)
async def generate_forecast(
    payload: ForecastRequest,
    session: SessionRecord = Depends(verify_session_access),
    service: ForecastingService = Depends(get_forecast_service),
) -> ForecastResponse:
    return await run_in_threadpool(service.forecast, session.id, payload)
