"""Bounded, session-scoped analytical query caching backed by SQLite."""

from __future__ import annotations

import hashlib
import json
import threading
from dataclasses import dataclass
from typing import Any

from app.core.config import Settings
from app.core.ids import utc_after_seconds_iso, utc_now_iso
from app.repositories.sqlite_db import SQLiteDatabase
from app.schemas.analysis import SqlExecuteResponse


@dataclass(frozen=True, slots=True)
class CacheStats:
    """In-process and persistent cache observability metrics."""

    session_entries: int
    session_bytes: int
    hits: int
    misses: int


class CacheService:
    """Session-isolated, TTL-bounded, LRU-evicted SQLite analytical cache."""

    def __init__(self, db: SQLiteDatabase, settings: Settings) -> None:
        self._db = db
        self._settings = settings
        self._lock = threading.Lock()
        self._hits_by_session: dict[str, int] = {}
        self._misses_by_session: dict[str, int] = {}

    @staticmethod
    def build_cache_key(
        *,
        session_id: str,
        dataset_fingerprints: list[tuple[str, str]],
        relationship_fingerprints: list[str],
        normalized_sql: str,
        max_query_rows: int,
        parameters: dict[str, Any] | None = None,
    ) -> tuple[str, str]:
        """Compute deterministic SHA-256 key encoding ownership, data state, joins, SQL & bounds."""
        ds_part = ",".join(f"{did}:{sha}" for did, sha in sorted(dataset_fingerprints))
        rel_part = ",".join(sorted(relationship_fingerprints))
        canonical = json.dumps(
            {
                "session_id": session_id,
                "datasets": ds_part,
                "relationships": rel_part,
                "sql": normalized_sql,
                "max_rows": max_query_rows,
                "params": parameters or {},
            },
            sort_keys=True,
            ensure_ascii=True,
        )
        key = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        return key, hashlib.sha256(ds_part.encode("utf-8")).hexdigest()

    def get(self, session_id: str, cache_key: str) -> SqlExecuteResponse | None:
        """Return cached deterministic result for session_id if present and unexpired."""
        if not self._settings.cache_enabled:
            return None

        now = utc_now_iso()
        with self._db.transaction() as conn:
            conn.execute(
                (
                    "DELETE FROM query_cache WHERE session_id = ? "
                    "AND expires_at IS NOT NULL AND expires_at <= ?;"
                ),
                (session_id, now),
            )
            row = conn.execute(
                """
                SELECT result_json, expires_at
                FROM query_cache
                WHERE cache_key = ? AND session_id = ?;
                """,
                (cache_key, session_id),
            ).fetchone()
            if row is None:
                with self._lock:
                    self._misses_by_session[session_id] = self._misses_by_session.get(session_id, 0) + 1
                return None

            if row["expires_at"] and str(row["expires_at"]) <= now:
                conn.execute(
                    "DELETE FROM query_cache WHERE cache_key = ? AND session_id = ?;", (cache_key, session_id)
                )
                with self._lock:
                    self._misses_by_session[session_id] = self._misses_by_session.get(session_id, 0) + 1
                return None

            conn.execute(
                "UPDATE query_cache SET last_accessed_at = ? WHERE cache_key = ? AND session_id = ?;",
                (now, cache_key, session_id),
            )

        try:
            cached = SqlExecuteResponse.model_validate_json(str(row["result_json"]))
        except Exception:
            self.delete_entry(session_id, cache_key)
            with self._lock:
                self._misses_by_session[session_id] = self._misses_by_session.get(session_id, 0) + 1
            return None

        with self._lock:
            self._hits_by_session[session_id] = self._hits_by_session.get(session_id, 0) + 1

        return cached.model_copy(
            update={
                "cache_hit": True,
                "cache_key_prefix": cache_key[:12],
                "execution_ms": 0,
            }
        )

    def put(
        self,
        *,
        session_id: str,
        cache_key: str,
        dataset_hashes: str,
        normalized_sql: str,
        response: SqlExecuteResponse,
    ) -> bool:
        """Persist successful deterministic query output respecting entry count and byte size caps."""
        if not self._settings.cache_enabled:
            return False

        payload_obj = response.model_copy(update={"cache_hit": False, "cache_key_prefix": cache_key[:12]})
        payload_json = payload_obj.model_dump_json()
        byte_size = len(payload_json.encode("utf-8"))
        if byte_size > self._settings.cache_max_bytes:
            return False

        now = utc_now_iso()
        expires = utc_after_seconds_iso(self._settings.cache_ttl_seconds)

        with self._db.transaction() as conn:
            conn.execute(
                (
                    "DELETE FROM query_cache WHERE session_id = ? "
                    "AND expires_at IS NOT NULL AND expires_at <= ?;"
                ),
                (session_id, now),
            )
            conn.execute(
                """
                INSERT INTO query_cache (
                    cache_key, session_id, dataset_hashes, normalized_sql,
                    result_json, created_at, expires_at, byte_size, last_accessed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    dataset_hashes = excluded.dataset_hashes,
                    normalized_sql = excluded.normalized_sql,
                    result_json = excluded.result_json,
                    expires_at = excluded.expires_at,
                    byte_size = excluded.byte_size,
                    last_accessed_at = excluded.last_accessed_at;
                """,
                (
                    cache_key,
                    session_id,
                    dataset_hashes,
                    normalized_sql,
                    payload_json,
                    now,
                    expires,
                    byte_size,
                    now,
                ),
            )
            self._enforce_bounds(conn, session_id)
        return True

    def _enforce_bounds(self, conn: Any, session_id: str) -> None:
        rows = conn.execute(
            """
            SELECT cache_key, byte_size
            FROM query_cache
            WHERE session_id = ?
            ORDER BY COALESCE(last_accessed_at, created_at) ASC, created_at ASC;
            """,
            (session_id,),
        ).fetchall()
        total_count = len(rows)
        total_bytes = sum(int(r["byte_size"] or 0) for r in rows)

        evict_keys: list[str] = []
        for r in rows:
            if (
                total_count <= self._settings.cache_max_entries
                and total_bytes <= self._settings.cache_max_bytes
            ):
                break
            evict_keys.append(str(r["cache_key"]))
            total_count -= 1
            total_bytes -= int(r["byte_size"] or 0)

        for k in evict_keys:
            conn.execute("DELETE FROM query_cache WHERE cache_key = ? AND session_id = ?;", (k, session_id))

    def delete_entry(self, session_id: str, cache_key: str) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "DELETE FROM query_cache WHERE cache_key = ? AND session_id = ?;",
                (cache_key, session_id),
            )

    def invalidate_session(self, session_id: str) -> int:
        with self._db.transaction() as conn:
            cur = conn.execute("DELETE FROM query_cache WHERE session_id = ?;", (session_id,))
            conn.execute("UPDATE dashboards SET invalidated = 1 WHERE session_id = ?;", (session_id,))
            return int(cur.rowcount)

    def stats(self, session_id: str) -> CacheStats:
        now = utc_now_iso()
        with self._db.transaction() as conn:
            conn.execute(
                (
                    "DELETE FROM query_cache WHERE session_id = ? "
                    "AND expires_at IS NOT NULL AND expires_at <= ?;"
                ),
                (session_id, now),
            )
            row = conn.execute(
                "SELECT COUNT(*) AS cnt, COALESCE(SUM(byte_size), 0) AS bytes "
                "FROM query_cache WHERE session_id = ?;",
                (session_id,),
            ).fetchone()
        with self._lock:
            hits = self._hits_by_session.get(session_id, 0)
            misses = self._misses_by_session.get(session_id, 0)
        return CacheStats(
            session_entries=int(row["cnt"]) if row else 0,
            session_bytes=int(row["bytes"]) if row else 0,
            hits=hits,
            misses=misses,
        )
