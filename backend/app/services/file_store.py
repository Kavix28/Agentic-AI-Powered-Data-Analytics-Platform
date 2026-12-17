"""Session-scoped local storage management with strict path-confinement guards."""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

from app.core.exceptions import AppError
from app.core.ids import is_valid_session_id


class FileStore:
    """Manages isolated session upload directories safely."""

    def __init__(self, upload_root: Path | str) -> None:
        self._root = Path(upload_root).resolve()
        self._root.mkdir(parents=True, exist_ok=True)

    @property
    def root(self) -> Path:
        return self._root

    def is_writable(self) -> bool:
        """Verify that upload_root exists and is writable."""
        return self._root.is_dir() and os.access(self._root, os.W_OK | os.R_OK)

    def session_dir(self, session_id: str) -> Path:
        """Resolve and validate that the session path stays strictly under upload_root."""
        if not is_valid_session_id(session_id):
            raise AppError(status_code=400, code="INVALID_SESSION_ID", message="Invalid session identifier.")
        raw_target = self._root / session_id
        if raw_target.is_symlink():
            raise AppError(status_code=400, code="INVALID_SESSION_ID", message="Invalid session path.")
        resolved = raw_target.resolve()
        if resolved.parent != self._root or not resolved.is_relative_to(self._root):
            raise AppError(status_code=400, code="INVALID_SESSION_ID", message="Invalid session path.")
        return resolved

    def dataset_file_path(self, session_id: str, dataset_id: str) -> Path:
        """Resolve a safe, confined CSV storage path inside the session directory."""
        if not dataset_id or "/" in dataset_id or "\\" in dataset_id or ".." in dataset_id:
            raise AppError(status_code=400, code="INVALID_DATASET_ID", message="Invalid dataset identifier.")
        sess_dir = self.session_dir(session_id)
        sess_dir.mkdir(parents=True, exist_ok=True)
        target = (sess_dir / f"{dataset_id}.csv").resolve()
        if target.parent != sess_dir or not target.is_relative_to(sess_dir):
            raise AppError(status_code=400, code="INVALID_DATASET_ID", message="Invalid dataset file path.")
        return target

    def temp_file_path(self, session_id: str, dataset_id: str) -> Path:
        """Resolve a safe temporary upload path inside the session directory."""
        sess_dir = self.session_dir(session_id)
        sess_dir.mkdir(parents=True, exist_ok=True)
        target = (sess_dir / f".{dataset_id}.tmp").resolve()
        if target.parent != sess_dir or not target.is_relative_to(sess_dir):
            raise AppError(status_code=400, code="INVALID_DATASET_ID", message="Invalid temp file path.")
        return target

    def report_file_path(self, session_id: str, report_id: str, extension: str) -> Path:
        """Resolve a strictly confined report artifact path beneath session/reports."""
        if (
            not report_id
            or not re.fullmatch(r"rep_[a-zA-Z0-9_-]{6,32}", report_id)
            or extension not in ("pdf", "csv", "md", "html")
        ):
            raise AppError(
                status_code=400, code="INVALID_REPORT_ID", message="Invalid report identifier or extension."
            )
        sess_dir = self.session_dir(session_id)
        reports_dir = (sess_dir / "reports").resolve()
        reports_dir.mkdir(parents=True, exist_ok=True)
        if reports_dir.is_symlink() or reports_dir.parent != sess_dir:
            raise AppError(status_code=400, code="INVALID_PATH", message="Invalid reports directory.")
        target = (reports_dir / f"{report_id}.{extension}").resolve()
        if target.parent != reports_dir or not target.is_relative_to(reports_dir):
            raise AppError(status_code=400, code="INVALID_PATH", message="Invalid report file path.")
        return target

    def delete_file(self, file_path: Path | str) -> None:
        """Safely remove a file strictly confined beneath upload_root."""
        resolved = Path(file_path).resolve()
        if not resolved.is_relative_to(self._root) or resolved == self._root:
            raise AppError(
                status_code=400,
                code="INVALID_PATH",
                message="Refusing file deletion outside root.",
            )
        if resolved.exists() and resolved.is_file() and not resolved.is_symlink():
            resolved.unlink()

    def delete_session_files(self, session_id: str) -> None:
        """Remove all stored files strictly inside the authorized session directory."""
        target = self.session_dir(session_id)
        if target.exists() and target.is_dir() and not target.is_symlink():
            shutil.rmtree(target)
