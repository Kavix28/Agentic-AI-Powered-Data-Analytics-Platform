"""Session lifecycle request and response schemas."""

from __future__ import annotations

from pydantic import BaseModel


class SessionCreateResponse(BaseModel):
    """Response returned when creating a new isolated workspace session."""

    session_id: str
    access_token: str | None = None
    created_at: str
    expires_at: str
    dataset_count: int = 0
    message_count: int = 0


class SessionDetailResponse(BaseModel):
    """Session state summary returned by GET /api/v1/sessions/{session_id}."""

    session_id: str
    created_at: str
    updated_at: str
    expires_at: str
    last_active_dataset_id: str | None = None
    dataset_count: int
    message_count: int
