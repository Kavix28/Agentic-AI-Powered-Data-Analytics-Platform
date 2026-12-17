"""Session-scoped aggregated data quality endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from starlette.concurrency import run_in_threadpool

from app.api.deps import get_quality_service, verify_session_access
from app.repositories.session_repo import SessionRecord
from app.schemas.dataset import SessionQualitySummaryResponse
from app.services.quality_service import QualityService

router = APIRouter(prefix="/sessions/{session_id}/quality", tags=["quality"])


@router.get(
    "",
    response_model=SessionQualitySummaryResponse,
    summary="Retrieve aggregated session data quality findings and cross-dataset referential checks",
)
async def get_session_quality(
    session: SessionRecord = Depends(verify_session_access),
    service: QualityService = Depends(get_quality_service),
) -> SessionQualitySummaryResponse:
    return await run_in_threadpool(service.summarize_session, session.id)
