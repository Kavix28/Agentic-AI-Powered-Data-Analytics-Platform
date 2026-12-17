"""SQLite repository for conversation messages, analysis runs, and dataset invalidation."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from app.core.ids import utc_now_iso
from app.repositories.sqlite_db import SQLiteDatabase
from app.schemas.chat import ChatAnalysisResponse, ExecutionMetaSchema, MessageItem, TokenUsageSchema


@dataclass(frozen=True, slots=True)
class AnalysisRunRecord:
    """Persisted metadata and outputs of a single analytical execution."""

    id: str
    session_id: str
    message_id: str | None
    intent: str
    status: str
    sql_text: str | None
    pandas_code: str | None
    provider: str | None
    model: str | None
    execution_ms: int
    retry_count: int
    dataset_ids: list[str]
    stage_timings_ms: dict[str, int]
    token_usage: TokenUsageSchema
    warnings: list[str]
    response: ChatAnalysisResponse | None
    invalidated: bool
    created_at: str


class ConversationRepository:
    """Session-scoped conversation memory and analysis run persistence."""

    def __init__(self, db: SQLiteDatabase) -> None:
        self._db = db

    def save_turn(
        self,
        *,
        session_id: str,
        user_message_id: str,
        question: str,
        assistant_message_id: str,
        response: ChatAnalysisResponse,
        dataset_ids: list[str],
        error_code: str | None = None,
    ) -> None:
        now = utc_now_iso()
        resp_json = response.model_dump_json()
        meta: ExecutionMetaSchema = response.execution_meta

        with self._db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO messages (id, session_id, role, content, response_json, created_at)
                VALUES (?, ?, 'user', ?, NULL, ?);
                """,
                (user_message_id, session_id, question, now),
            )
            conn.execute(
                """
                INSERT INTO messages (id, session_id, role, content, response_json, created_at)
                VALUES (?, ?, 'assistant', ?, ?, ?);
                """,
                (assistant_message_id, session_id, response.answer, resp_json, now),
            )
            conn.execute(
                """
                INSERT INTO analysis_runs (
                    id, session_id, message_id, intent, status, sql_text, pandas_code,
                    provider, model, cached, execution_ms, error_code, created_at,
                    dataset_ids_json, retry_count, stage_timings_json, token_usage_json,
                    warnings_json, response_json, invalidated
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0);
                """,
                (
                    response.analysis_id,
                    session_id,
                    assistant_message_id,
                    response.intent,
                    meta.status,
                    response.sql,
                    response.pandas_code,
                    meta.provider,
                    meta.model,
                    meta.total_duration_ms,
                    error_code,
                    now,
                    json.dumps(dataset_ids),
                    meta.retry_count,
                    json.dumps(meta.stage_durations_ms),
                    meta.token_usage.model_dump_json(),
                    json.dumps(response.warnings),
                    resp_json,
                ),
            )
            conn.execute(
                "UPDATE sessions SET updated_at = ? WHERE id = ?;",
                (now, session_id),
            )

    def list_messages(
        self,
        session_id: str,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[MessageItem], int]:
        with self._db.connection() as conn:
            total_row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM messages WHERE session_id = ?;",
                (session_id,),
            ).fetchone()
            total = int(total_row["cnt"]) if total_row else 0

            rows = conn.execute(
                """
                SELECT m.*, ar.id AS run_id, ar.invalidated AS run_invalidated
                FROM messages m
                LEFT JOIN analysis_runs ar ON ar.message_id = m.id AND ar.session_id = m.session_id
                WHERE m.session_id = ?
                ORDER BY m.created_at ASC, m.rowid ASC
                LIMIT ? OFFSET ?;
                """,
                (session_id, limit, offset),
            ).fetchall()

        items: list[MessageItem] = []
        for row in rows:
            resp_obj: ChatAnalysisResponse | None = None
            if row["response_json"]:
                resp_obj = ChatAnalysisResponse.model_validate_json(row["response_json"])
                if row["run_invalidated"]:
                    resp_obj.invalidated = True
            items.append(
                MessageItem(
                    message_id=str(row["id"]),
                    session_id=str(row["session_id"]),
                    role=row["role"],
                    content=str(row["content"]),
                    analysis_id=row["run_id"],
                    response=resp_obj,
                    created_at=str(row["created_at"]),
                )
            )
        return items, total

    def get_analysis_run(self, session_id: str, analysis_id: str) -> AnalysisRunRecord | None:
        with self._db.connection() as conn:
            row = conn.execute(
                "SELECT * FROM analysis_runs WHERE id = ? AND session_id = ?;",
                (analysis_id, session_id),
            ).fetchone()
        return self._row_to_run(row) if row else None

    def get_latest_sql_run(self, session_id: str) -> AnalysisRunRecord | None:
        """Retrieve the most recent non-invalidated run that executed validated SQL."""
        with self._db.connection() as conn:
            row = conn.execute(
                """
                SELECT * FROM analysis_runs
                WHERE session_id = ?
                  AND status = 'succeeded'
                  AND sql_text IS NOT NULL
                  AND invalidated = 0
                ORDER BY created_at DESC, rowid DESC
                LIMIT 1;
                """,
                (session_id,),
            ).fetchone()
        return self._row_to_run(row) if row else None

    def get_recent_context(self, session_id: str, limit: int = 6) -> list[dict[str, str]]:
        """Return bounded recent user/assistant turns for conversational coreference."""
        with self._db.connection() as conn:
            rows = conn.execute(
                """
                SELECT role, content FROM messages
                WHERE session_id = ?
                ORDER BY created_at DESC, rowid DESC
                LIMIT ?;
                """,
                (session_id, limit),
            ).fetchall()
        return [{"role": str(r["role"]), "content": str(r["content"])[:400]} for r in reversed(rows)]

    def mark_dataset_deleted(self, session_id: str, dataset_id: str) -> int:
        """Flag analysis runs referencing a deleted dataset as invalidated."""
        with self._db.transaction() as conn:
            rows = conn.execute(
                "SELECT id, dataset_ids_json FROM analysis_runs WHERE session_id = ? AND invalidated = 0;",
                (session_id,),
            ).fetchall()
            updated = 0
            for row in rows:
                ds_ids = json.loads(row["dataset_ids_json"] or "[]")
                if dataset_id in ds_ids:
                    conn.execute(
                        "UPDATE analysis_runs SET invalidated = 1 WHERE id = ? AND session_id = ?;",
                        (row["id"], session_id),
                    )
                    updated += 1
            return updated

    @staticmethod
    def _row_to_run(row: Any) -> AnalysisRunRecord:
        resp_obj = (
            ChatAnalysisResponse.model_validate_json(row["response_json"]) if row["response_json"] else None
        )
        if resp_obj is not None and row["invalidated"]:
            resp_obj.invalidated = True
        return AnalysisRunRecord(
            id=str(row["id"]),
            session_id=str(row["session_id"]),
            message_id=row["message_id"],
            intent=str(row["intent"]),
            status=str(row["status"]),
            sql_text=row["sql_text"],
            pandas_code=row["pandas_code"],
            provider=row["provider"],
            model=row["model"],
            execution_ms=int(row["execution_ms"]),
            retry_count=int(row["retry_count"]),
            dataset_ids=json.loads(row["dataset_ids_json"] or "[]"),
            stage_timings_ms=json.loads(row["stage_timings_json"] or "{}"),
            token_usage=TokenUsageSchema.model_validate_json(row["token_usage_json"] or "{}"),
            warnings=json.loads(row["warnings_json"] or "[]"),
            response=resp_obj,
            invalidated=bool(row["invalidated"]),
            created_at=str(row["created_at"]),
        )
