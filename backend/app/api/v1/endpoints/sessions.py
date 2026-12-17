"""Session lifecycle endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response, status

from app.api.deps import get_session_service, verify_session_access
from app.repositories.session_repo import SessionRecord
from app.schemas.session import SessionCreateResponse, SessionDetailResponse
from app.services.session_service import SessionService

router = APIRouter(prefix="/sessions", tags=["sessions"])


@router.post(
    "",
    response_model=SessionCreateResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create an isolated workspace session",
)
def create_session(
    service: SessionService = Depends(get_session_service),
) -> SessionCreateResponse:
    record, access_token = service.create_session_with_token()
    return SessionCreateResponse(
        session_id=record.id,
        access_token=access_token,
        created_at=record.created_at,
        expires_at=record.expires_at,
        dataset_count=record.dataset_count,
        message_count=record.message_count,
    )


@router.get(
    "/{session_id}",
    response_model=SessionDetailResponse,
    summary="Get session metadata",
)
def get_session(
    record: SessionRecord = Depends(verify_session_access),
) -> SessionDetailResponse:
    return SessionDetailResponse(
        session_id=record.id,
        created_at=record.created_at,
        updated_at=record.updated_at,
        expires_at=record.expires_at,
        last_active_dataset_id=record.last_active_dataset_id,
        dataset_count=record.dataset_count,
        message_count=record.message_count,
    )


@router.delete(
    "/{session_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a session and its associated data",
)
def delete_session(
    record: SessionRecord = Depends(verify_session_access),
    service: SessionService = Depends(get_session_service),
) -> Response:
    service.delete_session(record.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
