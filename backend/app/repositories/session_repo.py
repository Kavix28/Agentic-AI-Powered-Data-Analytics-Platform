"""Repository for session persistence and lifecycle queries."""

from __future__ import annotations

from dataclasses import dataclass

from app.repositories.sqlite_db import SQLiteDatabase


@dataclass(frozen=True, slots=True)
class SessionRecord:
    """Database representation of a workspace session."""

    id: str
    created_at: str
    updated_at: str
    expires_at: str
    last_active_dataset_id: str | None
    summary_text: str | None
    dataset_count: int = 0
    message_count: int = 0
    token_hash: str | None = None


class SessionRepository:
    """Parameterized CRUD operations for workspace sessions."""

    def __init__(self, db: SQLiteDatabase) -> None:
        self._db = db

    def create(
        self,
        *,
        session_id: str,
        created_at: str,
        expires_at: str,
        token_hash: str | None = None,
    ) -> SessionRecord:
        with self._db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO sessions (
                    id, created_at, updated_at, expires_at, last_active_dataset_id, summary_text, token_hash
                )
                VALUES (?, ?, ?, ?, NULL, NULL, ?);
                """,
                (session_id, created_at, created_at, expires_at, token_hash),
            )
        return SessionRecord(
            id=session_id,
            created_at=created_at,
            updated_at=created_at,
            expires_at=expires_at,
            last_active_dataset_id=None,
            summary_text=None,
            dataset_count=0,
            message_count=0,
            token_hash=token_hash,
        )

    def get(self, session_id: str) -> SessionRecord | None:
        with self._db.connection() as conn:
            row = conn.execute(
                """
                SELECT
                    s.id,
                    s.created_at,
                    s.updated_at,
                    s.expires_at,
                    s.last_active_dataset_id,
                    s.summary_text,
                    s.token_hash,
                    (SELECT COUNT(*) FROM datasets d WHERE d.session_id = s.id) AS dataset_count,
                    (SELECT COUNT(*) FROM messages m WHERE m.session_id = s.id) AS message_count
                FROM sessions s
                WHERE s.id = ?;
                """,
                (session_id,),
            ).fetchone()

        if row is None:
            return None

        return SessionRecord(
            id=str(row["id"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
            expires_at=str(row["expires_at"]),
            last_active_dataset_id=row["last_active_dataset_id"],
            summary_text=row["summary_text"],
            dataset_count=int(row["dataset_count"]),
            message_count=int(row["message_count"]),
            token_hash=row["token_hash"],
        )

    def delete(self, session_id: str) -> bool:
        with self._db.transaction() as conn:
            cursor = conn.execute("DELETE FROM sessions WHERE id = ?;", (session_id,))
            return cursor.rowcount > 0

    def list_expired_ids(self, now_iso: str) -> list[str]:
        with self._db.connection() as conn:
            rows = conn.execute(
                "SELECT id FROM sessions WHERE expires_at <= ?;",
                (now_iso,),
            ).fetchall()
            return [str(row["id"]) for row in rows]
