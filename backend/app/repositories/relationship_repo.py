"""Repository for session-scoped dataset join relationships."""

from __future__ import annotations

import json
from typing import Any

from app.repositories.sqlite_db import SQLiteDatabase
from app.schemas.relationship import RelationshipSchema


class RelationshipRepository:
    """Parameterized CRUD for candidate and confirmed dataset relationships."""

    def __init__(self, db: SQLiteDatabase) -> None:
        self._db = db

    def list_by_session(self, session_id: str) -> list[RelationshipSchema]:
        with self._db.connection() as conn:
            rows = conn.execute(
                """
                SELECT
                    r.*,
                    dl.table_name AS left_table,
                    dr.table_name AS right_table
                FROM dataset_relationships r
                INNER JOIN datasets dl ON dl.id = r.left_dataset_id AND dl.session_id = r.session_id
                INNER JOIN datasets dr ON dr.id = r.right_dataset_id AND dr.session_id = r.session_id
                WHERE r.session_id = ?
                ORDER BY r.confirmed DESC, r.confidence_score DESC, r.created_at ASC;
                """,
                (session_id,),
            ).fetchall()
        return [self._row_to_schema(row) for row in rows]

    def get(self, session_id: str, relationship_id: str) -> RelationshipSchema | None:
        with self._db.connection() as conn:
            row = conn.execute(
                """
                SELECT
                    r.*,
                    dl.table_name AS left_table,
                    dr.table_name AS right_table
                FROM dataset_relationships r
                INNER JOIN datasets dl ON dl.id = r.left_dataset_id AND dl.session_id = r.session_id
                INNER JOIN datasets dr ON dr.id = r.right_dataset_id AND dr.session_id = r.session_id
                WHERE r.id = ? AND r.session_id = ?;
                """,
                (relationship_id, session_id),
            ).fetchone()
        return self._row_to_schema(row) if row else None

    def replace_unconfirmed_for_session(
        self,
        session_id: str,
        candidates: list[RelationshipSchema],
    ) -> list[RelationshipSchema]:
        """Refresh unconfirmed auto-detected relationships while preserving user-confirmed ones."""
        with self._db.transaction() as conn:
            existing_confirmed = conn.execute(
                """
                SELECT left_dataset_id, left_column, right_dataset_id, right_column
                FROM dataset_relationships
                WHERE session_id = ? AND confirmed = 1;
                """,
                (session_id,),
            ).fetchall()
            confirmed_pairs = {
                (
                    str(r["left_dataset_id"]),
                    str(r["left_column"]),
                    str(r["right_dataset_id"]),
                    str(r["right_column"]),
                )
                for r in existing_confirmed
            }

            conn.execute(
                "DELETE FROM dataset_relationships WHERE session_id = ? AND confirmed = 0;",
                (session_id,),
            )

            for rel in candidates:
                pair = (rel.left_dataset_id, rel.left_column, rel.right_dataset_id, rel.right_column)
                rev_pair = (rel.right_dataset_id, rel.right_column, rel.left_dataset_id, rel.left_column)
                if pair in confirmed_pairs or rev_pair in confirmed_pairs:
                    continue
                self._insert_row(conn, rel)
            conn.execute("DELETE FROM query_cache WHERE session_id = ?;", (session_id,))
            conn.execute("UPDATE dashboards SET invalidated = 1 WHERE session_id = ?;", (session_id,))

        return self.list_by_session(session_id)

    def upsert(self, rel: RelationshipSchema) -> RelationshipSchema:
        """Create or update a relationship pair inside the active session."""
        with self._db.transaction() as conn:
            conn.execute(
                """
                DELETE FROM dataset_relationships
                WHERE session_id = ? AND (
                    (left_dataset_id = ? AND left_column = ? AND right_dataset_id = ? AND right_column = ?)
                    OR
                    (left_dataset_id = ? AND left_column = ? AND right_dataset_id = ? AND right_column = ?)
                );
                """,
                (
                    rel.session_id,
                    rel.left_dataset_id,
                    rel.left_column,
                    rel.right_dataset_id,
                    rel.right_column,
                    rel.right_dataset_id,
                    rel.right_column,
                    rel.left_dataset_id,
                    rel.left_column,
                ),
            )
            self._insert_row(conn, rel)
            conn.execute("DELETE FROM query_cache WHERE session_id = ?;", (rel.session_id,))
            conn.execute("UPDATE dashboards SET invalidated = 1 WHERE session_id = ?;", (rel.session_id,))
        return rel

    def delete(self, session_id: str, relationship_id: str) -> bool:
        with self._db.transaction() as conn:
            cursor = conn.execute(
                "DELETE FROM dataset_relationships WHERE id = ? AND session_id = ?;",
                (relationship_id, session_id),
            )
            if cursor.rowcount > 0:
                conn.execute("DELETE FROM query_cache WHERE session_id = ?;", (session_id,))
                conn.execute("UPDATE dashboards SET invalidated = 1 WHERE session_id = ?;", (session_id,))
                return True
            return False

    @staticmethod
    def _insert_row(conn: Any, rel: RelationshipSchema) -> None:
        conn.execute(
            """
            INSERT INTO dataset_relationships (
                id, session_id, left_dataset_id, left_column, right_dataset_id, right_column,
                match_ratio, confirmed, created_at, cardinality, confidence_score,
                evidence_json, join_risks_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                rel.relationship_id,
                rel.session_id,
                rel.left_dataset_id,
                rel.left_column,
                rel.right_dataset_id,
                rel.right_column,
                rel.match_ratio,
                1 if rel.confirmed else 0,
                rel.created_at,
                rel.cardinality,
                rel.confidence_score,
                json.dumps(rel.evidence),
                json.dumps(rel.join_risks),
            ),
        )

    @staticmethod
    def _row_to_schema(row: Any) -> RelationshipSchema:
        return RelationshipSchema(
            relationship_id=str(row["id"]),
            session_id=str(row["session_id"]),
            left_dataset_id=str(row["left_dataset_id"]),
            left_table=str(row["left_table"]),
            left_column=str(row["left_column"]),
            right_dataset_id=str(row["right_dataset_id"]),
            right_table=str(row["right_table"]),
            right_column=str(row["right_column"]),
            cardinality=row["cardinality"],
            match_ratio=float(row["match_ratio"]),
            confidence_score=float(row["confidence_score"]),
            confirmed=bool(row["confirmed"]),
            evidence=json.loads(row["evidence_json"]),
            join_risks=json.loads(row["join_risks_json"]),
            created_at=str(row["created_at"]),
        )
