"""Session-scoped explainable statistical anomaly detection endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from starlette.concurrency import run_in_threadpool

from app.api.deps import get_anomaly_detector, verify_session_access
from app.repositories.session_repo import SessionRecord
from app.schemas.anomaly import AnomalyDetectRequest, AnomalyDetectResponse
from app.services.anomaly_detector import AnomalyDetector

router = APIRouter(prefix="/sessions/{session_id}/anomalies", tags=["anomalies"])


@router.post(
    "/detect",
    response_model=AnomalyDetectResponse,
    summary="Detect statistical anomalies (IQR, MAD, Isolation Forest) with explanations",
)
async def detect_anomalies(
    payload: AnomalyDetectRequest,
    session: SessionRecord = Depends(verify_session_access),
    detector: AnomalyDetector = Depends(get_anomaly_detector),
) -> AnomalyDetectResponse:
    return await run_in_threadpool(detector.detect, session.id, payload)
