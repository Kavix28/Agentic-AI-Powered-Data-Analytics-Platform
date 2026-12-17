"""SQLite persistence repository for session-scoped dashboards."""

from __future__ import annotations

import json

from app.repositories.sqlite_db import SQLiteDatabase
from app.schemas.dashboard import DashboardFilterInput, DashboardResponse


class DashboardRepository:
    """Parameterized CRUD for generated session dashboards and invalidation."""

    def __init__(self, db: SQLiteDatabase) -> None:
        self._db = db

    def save(
        self,
        *,
        dashboard: DashboardResponse,
        fingerprint: str,
        filters: DashboardFilterInput | None,
    ) -> DashboardResponse:
        with self._db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO dashboards (
                    id, session_id, title, dataset_ids_json, fingerprint,
                    filters_json, payload_json, invalidated, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    title = excluded.title,
                    dataset_ids_json = excluded.dataset_ids_json,
                    fingerprint = excluded.fingerprint,
                    filters_json = excluded.filters_json,
                    payload_json = excluded.payload_json,
                    invalidated = excluded.invalidated,
                    updated_at = excluded.updated_at;
                """,
                (
                    dashboard.dashboard_id,
                    dashboard.session_id,
                    dashboard.title,
                    json.dumps(dashboard.dataset_ids),
                    fingerprint,
                    filters.model_dump_json() if filters else "{}",
                    dashboard.model_dump_json(),
                    1 if dashboard.invalidated else 0,
                    dashboard.generated_at,
                    dashboard.updated_at,
                ),
            )
        return dashboard

    def list_by_session(self, session_id: str) -> list[DashboardResponse]:
        with self._db.connection() as conn:
            rows = conn.execute(
                """
                SELECT payload_json, invalidated
                FROM dashboards
                WHERE session_id = ?
                ORDER BY updated_at DESC;
                """,
                (session_id,),
            ).fetchall()
        items: list[DashboardResponse] = []
        for row in rows:
            parsed = DashboardResponse.model_validate_json(str(row["payload_json"]))
            if row["invalidated"]:
                parsed = parsed.model_copy(update={"invalidated": True})
            items.append(parsed)
        return items

    def get(self, session_id: str, dashboard_id: str) -> DashboardResponse | None:
        with self._db.connection() as conn:
            row = conn.execute(
                """
                SELECT payload_json, invalidated
                FROM dashboards
                WHERE id = ? AND session_id = ?;
                """,
                (dashboard_id, session_id),
            ).fetchone()
        if row is None:
            return None
        parsed = DashboardResponse.model_validate_json(str(row["payload_json"]))
        if row["invalidated"]:
            parsed = parsed.model_copy(update={"invalidated": True})
        return parsed

    def get_filters(self, session_id: str, dashboard_id: str) -> DashboardFilterInput | None:
        with self._db.connection() as conn:
            row = conn.execute(
                "SELECT filters_json FROM dashboards WHERE id = ? AND session_id = ?;",
                (dashboard_id, session_id),
            ).fetchone()
        if row is None or not row["filters_json"] or row["filters_json"] == "{}":
            return None
        return DashboardFilterInput.model_validate_json(str(row["filters_json"]))

    def delete(self, session_id: str, dashboard_id: str) -> bool:
        with self._db.transaction() as conn:
            cur = conn.execute(
                "DELETE FROM dashboards WHERE id = ? AND session_id = ?;",
                (dashboard_id, session_id),
            )
            return cur.rowcount > 0
