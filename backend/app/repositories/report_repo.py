"""SQLite persistence repository for session-scoped generated analytical reports."""

from __future__ import annotations

import json
from dataclasses import dataclass

from app.core.ids import utc_now_iso
from app.repositories.sqlite_db import SQLiteDatabase
from app.schemas.report import ReportArtifactSummary, ReportFormat, ReportPreviewPayload


@dataclass(frozen=True, slots=True)
class ReportRecord:
    """Internal stored report metadata including confined storage path."""

    id: str
    session_id: str
    title: str
    format: ReportFormat
    file_path: str
    size_bytes: int
    row_count: int
    chart_count: int
    generation_ms: int
    dataset_ids: list[str]
    analysis_ids: list[str]
    sections: list[str]
    preview_json: str
    created_at: str
    expires_at: str


class ReportRepository:
    """Parameterized CRUD for generated session report artifacts."""

    def __init__(self, db: SQLiteDatabase) -> None:
        self._db = db

    def create(self, record: ReportRecord) -> ReportRecord:
        with self._db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO reports (
                    id, session_id, title, format, dataset_ids_json, analysis_ids_json,
                    sections_json, file_path, size_bytes, row_count, chart_count,
                    generation_ms, preview_json, created_at, expires_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    record.id,
                    record.session_id,
                    record.title,
                    record.format,
                    json.dumps(record.dataset_ids),
                    json.dumps(record.analysis_ids),
                    json.dumps(record.sections),
                    record.file_path,
                    record.size_bytes,
                    record.row_count,
                    record.chart_count,
                    record.generation_ms,
                    record.preview_json,
                    record.created_at,
                    record.expires_at,
                ),
            )
        return record

    def list_by_session(self, session_id: str) -> list[ReportRecord]:
        now = utc_now_iso()
        with self._db.connection() as conn:
            rows = conn.execute(
                """
                SELECT *
                FROM reports
                WHERE session_id = ? AND expires_at > ?
                ORDER BY created_at DESC;
                """,
                (session_id, now),
            ).fetchall()
        return [self._row_to_record(r) for r in rows]

    def get(self, session_id: str, report_id: str) -> ReportRecord | None:
        now = utc_now_iso()
        with self._db.connection() as conn:
            row = conn.execute(
                """
                SELECT *
                FROM reports
                WHERE id = ? AND session_id = ? AND expires_at > ?;
                """,
                (report_id, session_id, now),
            ).fetchone()
        return self._row_to_record(row) if row else None

    def delete(self, session_id: str, report_id: str) -> ReportRecord | None:
        with self._db.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM reports WHERE id = ? AND session_id = ?;",
                (report_id, session_id),
            ).fetchone()
            if row is None:
                return None
            rec = self._row_to_record(row)
            conn.execute("DELETE FROM reports WHERE id = ? AND session_id = ?;", (report_id, session_id))
            return rec

    @staticmethod
    def to_summary(
        rec: ReportRecord, *, include_preview: bool = False, markdown_preview: str | None = None
    ) -> ReportArtifactSummary:
        ext_map = {"pdf": "pdf", "csv": "csv", "markdown": "md", "html": "html"}
        slug = "".join(c if c.isalnum() else "_" for c in rec.title.lower()).strip("_")[:40] or "report"
        preview_obj = None
        if include_preview and rec.preview_json and rec.preview_json != "{}":
            preview_obj = ReportPreviewPayload.model_validate_json(rec.preview_json)
        return ReportArtifactSummary(
            report_id=rec.id,
            session_id=rec.session_id,
            title=rec.title,
            format=rec.format,
            safe_filename=f"datalens_{slug}_{rec.id}.{ext_map[rec.format]}",
            dataset_ids=rec.dataset_ids,
            analysis_ids=rec.analysis_ids,
            sections=rec.sections,  # type: ignore[arg-type]
            size_bytes=rec.size_bytes,
            row_count=rec.row_count,
            chart_count=rec.chart_count,
            generation_ms=rec.generation_ms,
            created_at=rec.created_at,
            expires_at=rec.expires_at,
            preview=preview_obj,
            markdown_preview=markdown_preview,
        )

    @staticmethod
    def _row_to_record(row: object) -> ReportRecord:
        return ReportRecord(
            id=str(row["id"]),  # type: ignore[index]
            session_id=str(row["session_id"]),  # type: ignore[index]
            title=str(row["title"]),  # type: ignore[index]
            format=row["format"],  # type: ignore[index]
            file_path=str(row["file_path"]),  # type: ignore[index]
            size_bytes=int(row["size_bytes"]),  # type: ignore[index]
            row_count=int(row["row_count"]),  # type: ignore[index]
            chart_count=int(row["chart_count"]),  # type: ignore[index]
            generation_ms=int(row["generation_ms"]),  # type: ignore[index]
            dataset_ids=json.loads(row["dataset_ids_json"] or "[]"),  # type: ignore[index]
            analysis_ids=json.loads(row["analysis_ids_json"] or "[]"),  # type: ignore[index]
            sections=json.loads(row["sections_json"] or "[]"),  # type: ignore[index]
            preview_json=str(row["preview_json"] or "{}"),  # type: ignore[index]
            created_at=str(row["created_at"]),  # type: ignore[index]
            expires_at=str(row["expires_at"]),  # type: ignore[index]
        )
