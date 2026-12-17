"""Session lifecycle service coordinating database records and file storage."""

from __future__ import annotations

from app.core.config import Settings
from app.core.exceptions import AppError
from app.core.ids import (
    generate_session_id,
    generate_session_token,
    hash_token,
    is_valid_session_id,
    utc_after_hours_iso,
    utc_now_iso,
)
from app.repositories.session_repo import SessionRecord, SessionRepository
from app.services.file_store import FileStore


class SessionService:
    """Creates, retrieves, expires, and deletes isolated workspace sessions."""

    def __init__(self, repo: SessionRepository, file_store: FileStore, settings: Settings) -> None:
        self._repo = repo
        self._file_store = file_store
        self._settings = settings

    def create_session(self) -> SessionRecord:
        record, _ = self.create_session_with_token()
        return record

    def create_session_with_token(self) -> tuple[SessionRecord, str]:
        session_id = generate_session_id()
        access_token = generate_session_token()
        created_at = utc_now_iso()
        expires_at = utc_after_hours_iso(self._settings.session_ttl_hours)
        record = self._repo.create(
            session_id=session_id,
            created_at=created_at,
            expires_at=expires_at,
            token_hash=hash_token(access_token),
        )
        return record, access_token

    def get_session(self, session_id: str) -> SessionRecord:
        if not is_valid_session_id(session_id):
            raise AppError(
                status_code=400,
                code="INVALID_SESSION_ID",
                message="Invalid session identifier format.",
            )
        record = self._repo.get(session_id)
        if record is None:
            raise AppError(
                status_code=404,
                code="SESSION_NOT_FOUND",
                message="Session was not found.",
            )
        if record.expires_at <= utc_now_iso():
            self.delete_session(session_id)
            raise AppError(
                status_code=404,
                code="SESSION_EXPIRED",
                message="Session has expired.",
            )
        return record

    def delete_session(self, session_id: str) -> None:
        if not is_valid_session_id(session_id):
            raise AppError(
                status_code=400,
                code="INVALID_SESSION_ID",
                message="Invalid session identifier format.",
            )
        deleted = self._repo.delete(session_id)
        self._file_store.delete_session_files(session_id)
        if not deleted:
            raise AppError(
                status_code=404,
                code="SESSION_NOT_FOUND",
                message="Session was not found.",
            )

    def purge_expired_sessions(self) -> int:
        expired_ids = self._repo.list_expired_ids(utc_now_iso())
        for sid in expired_ids:
            self._repo.delete(sid)
            if is_valid_session_id(sid):
                self._file_store.delete_session_files(sid)
        return len(expired_ids)
