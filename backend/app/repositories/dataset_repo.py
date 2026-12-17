"""Repository for session-scoped datasets, columns, and dependent cache invalidation."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from app.repositories.sqlite_db import SQLiteDatabase
from app.schemas.dataset import (
    ColumnSchema,
    DataQualityReport,
    DatasetProfileResponse,
    DatasetSummary,
)


@dataclass(frozen=True, slots=True)
class DatasetRecord:
    """Internal dataset metadata row including confined file path."""

    id: str
    session_id: str
    original_filename: str
    table_name: str
    file_path: str
    sha256: str
    row_count: int
    column_count: int
    file_size_bytes: int
    quality_score: float
    missing_value_count: int
    duplicate_row_count: int
    processing_status: str
    profile_json: str
    quality_report_json: str
    normalization_notes_json: str
    suggested_questions_json: str
    created_at: str


class DatasetRepository:
    """Parameterized CRUD operations for session-scoped datasets and columns."""

    def __init__(self, db: SQLiteDatabase) -> None:
        self._db = db

    def count_by_session(self, session_id: str) -> int:
        with self._db.connection() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM datasets WHERE session_id = ?;",
                (session_id,),
            ).fetchone()
            return int(row["cnt"]) if row else 0

    def find_by_sha256(self, session_id: str, sha256: str) -> DatasetRecord | None:
        with self._db.connection() as conn:
            row = conn.execute(
                "SELECT * FROM datasets WHERE session_id = ? AND sha256 = ?;",
                (session_id, sha256),
            ).fetchone()
            return self._row_to_record(row) if row else None

    def list_table_names(self, session_id: str) -> set[str]:
        with self._db.connection() as conn:
            rows = conn.execute(
                "SELECT table_name FROM datasets WHERE session_id = ?;",
                (session_id,),
            ).fetchall()
            return {str(row["table_name"]) for row in rows}

    def create(
        self,
        *,
        record: DatasetRecord,
        columns: list[ColumnSchema],
        column_date_formats: dict[str, str | None] | None = None,
    ) -> None:
        date_fmts = column_date_formats or {}
        with self._db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO datasets (
                    id, session_id, original_filename, table_name, file_path,
                    sha256, row_count, column_count, file_size_bytes, quality_score,
                    missing_value_count, duplicate_row_count, processing_status,
                    profile_json, quality_report_json, normalization_notes_json,
                    suggested_questions_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    record.id,
                    record.session_id,
                    record.original_filename,
                    record.table_name,
                    record.file_path,
                    record.sha256,
                    record.row_count,
                    record.column_count,
                    record.file_size_bytes,
                    record.quality_score,
                    record.missing_value_count,
                    record.duplicate_row_count,
                    record.processing_status,
                    record.profile_json,
                    record.quality_report_json,
                    record.normalization_notes_json,
                    record.suggested_questions_json,
                    record.created_at,
                ),
            )
            for col in columns:
                conn.execute(
                    """
                    INSERT INTO dataset_columns (
                        id, dataset_id, ordinal_position, raw_name, sanitized_name,
                        inferred_type, physical_type, classification, nullable,
                        null_count, missing_pct, unique_count, stats_json,
                        sample_values_json, date_parsing_confidence, ambiguous_date_format
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        col.column_id,
                        record.id,
                        col.ordinal_position,
                        col.original_name,
                        col.column_name,
                        col.logical_type,
                        col.physical_type,
                        col.classification,
                        1 if col.nullable else 0,
                        col.missing_count,
                        col.missing_pct,
                        col.unique_count,
                        json.dumps({"date_format": date_fmts.get(col.column_name)}),
                        json.dumps(col.sample_values),
                        col.date_parsing_confidence,
                        1 if col.ambiguous_date_format else 0,
                    ),
                )
            # Invalidate stale query cache & saved dashboards for this session on dataset change
            conn.execute("DELETE FROM query_cache WHERE session_id = ?;", (record.session_id,))
            conn.execute("UPDATE dashboards SET invalidated = 1 WHERE session_id = ?;", (record.session_id,))
            conn.execute(
                "UPDATE sessions SET updated_at = ?, last_active_dataset_id = ? WHERE id = ?;",
                (record.created_at, record.id, record.session_id),
            )

    def get(self, session_id: str, dataset_id: str) -> DatasetRecord | None:
        with self._db.connection() as conn:
            row = conn.execute(
                "SELECT * FROM datasets WHERE id = ? AND session_id = ?;",
                (dataset_id, session_id),
            ).fetchone()
            return self._row_to_record(row) if row else None

    def list_by_session(self, session_id: str) -> list[DatasetRecord]:
        with self._db.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM datasets WHERE session_id = ? ORDER BY created_at ASC;",
                (session_id,),
            ).fetchall()
            return [self._row_to_record(row) for row in rows]

    def get_columns(self, session_id: str, dataset_id: str) -> list[ColumnSchema]:
        with self._db.connection() as conn:
            rows = conn.execute(
                """
                SELECT dc.*
                FROM dataset_columns dc
                INNER JOIN datasets d ON d.id = dc.dataset_id
                WHERE d.id = ? AND d.session_id = ?
                ORDER BY dc.ordinal_position ASC;
                """,
                (dataset_id, session_id),
            ).fetchall()
        return [
            ColumnSchema(
                column_id=str(row["id"]),
                ordinal_position=int(row["ordinal_position"]),
                original_name=str(row["raw_name"]),
                column_name=str(row["sanitized_name"]),
                logical_type=row["inferred_type"],
                physical_type=str(row["physical_type"]),
                classification=row["classification"],
                nullable=bool(row["nullable"]),
                missing_count=int(row["null_count"]),
                missing_pct=float(row["missing_pct"]),
                unique_count=int(row["unique_count"]),
                sample_values=json.loads(row["sample_values_json"]),
                date_parsing_confidence=row["date_parsing_confidence"],
                ambiguous_date_format=bool(row["ambiguous_date_format"]),
            )
            for row in rows
        ]

    def get_column_date_formats(self, session_id: str, dataset_id: str) -> dict[str, str | None]:
        with self._db.connection() as conn:
            rows = conn.execute(
                """
                SELECT dc.sanitized_name, dc.stats_json
                FROM dataset_columns dc
                INNER JOIN datasets d ON d.id = dc.dataset_id
                WHERE d.id = ? AND d.session_id = ?;
                """,
                (dataset_id, session_id),
            ).fetchall()
        result: dict[str, str | None] = {}
        for row in rows:
            meta = json.loads(row["stats_json"] or "{}")
            result[str(row["sanitized_name"])] = meta.get("date_format")
        return result

    def delete(self, session_id: str, dataset_id: str) -> DatasetRecord | None:
        """Delete a dataset, dependent relationships, and query cache inside one transaction."""
        with self._db.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM datasets WHERE id = ? AND session_id = ?;",
                (dataset_id, session_id),
            ).fetchone()
            if row is None:
                return None
            record = self._row_to_record(row)
            conn.execute(
                """
                DELETE FROM dataset_relationships
                WHERE session_id = ? AND (left_dataset_id = ? OR right_dataset_id = ?);
                """,
                (session_id, dataset_id, dataset_id),
            )
            conn.execute("DELETE FROM query_cache WHERE session_id = ?;", (session_id,))
            conn.execute("UPDATE dashboards SET invalidated = 1 WHERE session_id = ?;", (session_id,))
            conn.execute(
                "DELETE FROM datasets WHERE id = ? AND session_id = ?;",
                (dataset_id, session_id),
            )
            return record

    def to_summary(
        self,
        record: DatasetRecord,
        columns: list[ColumnSchema],
        preview_rows: list[dict[str, Any]] | None = None,
    ) -> DatasetSummary:
        return DatasetSummary(
            dataset_id=record.id,
            session_id=record.session_id,
            original_filename=record.original_filename,
            table_name=record.table_name,
            file_size_bytes=record.file_size_bytes,
            sha256=record.sha256,
            row_count=record.row_count,
            column_count=record.column_count,
            missing_value_count=record.missing_value_count,
            duplicate_row_count=record.duplicate_row_count,
            quality_score=record.quality_score,
            processing_status=record.processing_status,
            normalization_notes=json.loads(record.normalization_notes_json),
            created_at=record.created_at,
            columns=columns,
            preview_rows=preview_rows or [],
            suggested_questions=json.loads(record.suggested_questions_json),
        )

    def parse_profile(self, record: DatasetRecord) -> DatasetProfileResponse:
        payload = json.loads(record.profile_json)
        return DatasetProfileResponse.model_validate(payload)

    def parse_quality_report(self, record: DatasetRecord) -> DataQualityReport:
        payload = json.loads(record.quality_report_json)
        return DataQualityReport.model_validate(payload)

    @staticmethod
    def _row_to_record(row: Any) -> DatasetRecord:
        return DatasetRecord(
            id=str(row["id"]),
            session_id=str(row["session_id"]),
            original_filename=str(row["original_filename"]),
            table_name=str(row["table_name"]),
            file_path=str(row["file_path"]),
            sha256=str(row["sha256"]),
            row_count=int(row["row_count"]),
            column_count=int(row["column_count"]),
            file_size_bytes=int(row["file_size_bytes"]),
            quality_score=float(row["quality_score"]),
            missing_value_count=int(row["missing_value_count"]),
            duplicate_row_count=int(row["duplicate_row_count"]),
            processing_status=str(row["processing_status"]),
            profile_json=str(row["profile_json"]),
            quality_report_json=str(row["quality_report_json"]),
            normalization_notes_json=str(row["normalization_notes_json"]),
            suggested_questions_json=str(row["suggested_questions_json"]),
            created_at=str(row["created_at"]),
        )
