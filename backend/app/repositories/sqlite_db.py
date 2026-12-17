"""SQLite connection management, explicit transactions, and schema versioning."""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from app.core.ids import utc_now_iso

SCHEMA_V1_SQL = """
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    last_active_dataset_id TEXT,
    summary_text TEXT
);

CREATE TABLE IF NOT EXISTS datasets (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    original_filename TEXT NOT NULL,
    table_name TEXT NOT NULL,
    file_path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    row_count INTEGER NOT NULL,
    column_count INTEGER NOT NULL,
    file_size_bytes INTEGER NOT NULL,
    quality_score REAL NOT NULL DEFAULT 100.0,
    profile_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(session_id, table_name)
);

CREATE TABLE IF NOT EXISTS dataset_columns (
    id TEXT PRIMARY KEY,
    dataset_id TEXT NOT NULL REFERENCES datasets(id) ON DELETE CASCADE,
    ordinal_position INTEGER NOT NULL,
    raw_name TEXT NOT NULL,
    sanitized_name TEXT NOT NULL,
    inferred_type TEXT NOT NULL,
    nullable INTEGER NOT NULL,
    null_count INTEGER NOT NULL,
    unique_count INTEGER NOT NULL,
    stats_json TEXT NOT NULL,
    sample_values_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dataset_relationships (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    left_dataset_id TEXT NOT NULL REFERENCES datasets(id) ON DELETE CASCADE,
    left_column TEXT NOT NULL,
    right_dataset_id TEXT NOT NULL REFERENCES datasets(id) ON DELETE CASCADE,
    right_column TEXT NOT NULL,
    match_ratio REAL NOT NULL,
    confirmed INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK(role IN ('user', 'assistant')),
    content TEXT NOT NULL,
    response_json TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS analysis_runs (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    message_id TEXT REFERENCES messages(id) ON DELETE SET NULL,
    intent TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('running', 'succeeded', 'failed')),
    sql_text TEXT,
    pandas_code TEXT,
    provider TEXT,
    model TEXT,
    cached INTEGER NOT NULL DEFAULT 0,
    execution_ms INTEGER NOT NULL DEFAULT 0,
    error_code TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS query_cache (
    cache_key TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    dataset_hashes TEXT NOT NULL,
    normalized_sql TEXT NOT NULL,
    result_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_datasets_session ON datasets(session_id);
CREATE INDEX IF NOT EXISTS idx_dataset_columns_dataset ON dataset_columns(dataset_id);
CREATE INDEX IF NOT EXISTS idx_relationships_session ON dataset_relationships(session_id);
CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, created_at);
CREATE INDEX IF NOT EXISTS idx_analysis_runs_session ON analysis_runs(session_id, created_at);
CREATE INDEX IF NOT EXISTS idx_query_cache_session ON query_cache(session_id);
"""

SCHEMA_V2_SQL = """
ALTER TABLE datasets ADD COLUMN missing_value_count INTEGER NOT NULL DEFAULT 0;
ALTER TABLE datasets ADD COLUMN duplicate_row_count INTEGER NOT NULL DEFAULT 0;
ALTER TABLE datasets ADD COLUMN processing_status TEXT NOT NULL DEFAULT 'ready';
ALTER TABLE datasets ADD COLUMN quality_report_json TEXT NOT NULL DEFAULT '{}';
ALTER TABLE datasets ADD COLUMN normalization_notes_json TEXT NOT NULL DEFAULT '[]';
ALTER TABLE datasets ADD COLUMN suggested_questions_json TEXT NOT NULL DEFAULT '[]';

ALTER TABLE dataset_columns ADD COLUMN physical_type TEXT NOT NULL DEFAULT 'VARCHAR';
ALTER TABLE dataset_columns ADD COLUMN classification TEXT NOT NULL DEFAULT 'unknown';
ALTER TABLE dataset_columns ADD COLUMN missing_pct REAL NOT NULL DEFAULT 0.0;
ALTER TABLE dataset_columns ADD COLUMN date_parsing_confidence REAL;
ALTER TABLE dataset_columns ADD COLUMN ambiguous_date_format INTEGER NOT NULL DEFAULT 0;

ALTER TABLE dataset_relationships ADD COLUMN cardinality TEXT NOT NULL DEFAULT 'many_to_many';
ALTER TABLE dataset_relationships ADD COLUMN confidence_score REAL NOT NULL DEFAULT 0.0;
ALTER TABLE dataset_relationships ADD COLUMN evidence_json TEXT NOT NULL DEFAULT '[]';
ALTER TABLE dataset_relationships ADD COLUMN join_risks_json TEXT NOT NULL DEFAULT '[]';
"""

SCHEMA_V3_SQL = """
ALTER TABLE analysis_runs ADD COLUMN dataset_ids_json TEXT NOT NULL DEFAULT '[]';
ALTER TABLE analysis_runs ADD COLUMN retry_count INTEGER NOT NULL DEFAULT 0;
ALTER TABLE analysis_runs ADD COLUMN stage_timings_json TEXT NOT NULL DEFAULT '{}';
ALTER TABLE analysis_runs ADD COLUMN token_usage_json TEXT NOT NULL DEFAULT '{}';
ALTER TABLE analysis_runs ADD COLUMN warnings_json TEXT NOT NULL DEFAULT '[]';
ALTER TABLE analysis_runs ADD COLUMN response_json TEXT;
ALTER TABLE analysis_runs ADD COLUMN invalidated INTEGER NOT NULL DEFAULT 0;
"""

SCHEMA_V4_SQL = """
ALTER TABLE sessions ADD COLUMN token_hash TEXT;

ALTER TABLE query_cache ADD COLUMN expires_at TEXT;
ALTER TABLE query_cache ADD COLUMN byte_size INTEGER NOT NULL DEFAULT 0;
ALTER TABLE query_cache ADD COLUMN last_accessed_at TEXT;

CREATE TABLE IF NOT EXISTS dashboards (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    dataset_ids_json TEXT NOT NULL DEFAULT '[]',
    fingerprint TEXT NOT NULL,
    filters_json TEXT NOT NULL DEFAULT '{}',
    payload_json TEXT NOT NULL,
    invalidated INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS reports (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    format TEXT NOT NULL,
    dataset_ids_json TEXT NOT NULL DEFAULT '[]',
    analysis_ids_json TEXT NOT NULL DEFAULT '[]',
    sections_json TEXT NOT NULL DEFAULT '[]',
    file_path TEXT NOT NULL,
    size_bytes INTEGER NOT NULL DEFAULT 0,
    row_count INTEGER NOT NULL DEFAULT 0,
    chart_count INTEGER NOT NULL DEFAULT 0,
    generation_ms INTEGER NOT NULL DEFAULT 0,
    preview_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_dashboards_session ON dashboards(session_id, updated_at);
CREATE INDEX IF NOT EXISTS idx_reports_session ON reports(session_id, created_at);
CREATE INDEX IF NOT EXISTS idx_query_cache_accessed ON query_cache(session_id, last_accessed_at);
"""

MIGRATIONS: tuple[tuple[int, str, str], ...] = (
    (
        1,
        "Initial core schema: sessions, datasets, columns, relationships, messages, runs, cache",
        SCHEMA_V1_SQL,
    ),
    (
        2,
        "Phase 2 dataset profiling, column inference metadata, quality report, and relationship details",
        SCHEMA_V2_SQL,
    ),
    (
        3,
        "Phase 3 observability, stage timings, token usage, and dataset deletion invalidation",
        SCHEMA_V3_SQL,
    ),
    (
        4,
        "Phase 5 session token hash, bounded query cache TTL/LRU, dashboards, and report artifacts",
        SCHEMA_V4_SQL,
    ),
)


class SQLiteDatabase:
    """Thread-safe SQLite database manager with explicit transactions and migrations."""

    def __init__(self, db_path: Path | str) -> None:
        self._raw_path = str(db_path)
        self._is_memory = self._raw_path == ":memory:"
        self._lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None

        if not self._is_memory:
            Path(self._raw_path).parent.mkdir(parents=True, exist_ok=True)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(
            self._raw_path,
            timeout=15.0,
            isolation_level=None,
            check_same_thread=False,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA busy_timeout = 5000;")
        if not self._is_memory:
            conn.execute("PRAGMA journal_mode = WAL;")
        return conn

    def _get_connection(self) -> sqlite3.Connection:
        if self._conn is None:
            self._conn = self._connect()
        return self._conn

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        """Yield the configured SQLite connection under re-entrant lock for reads."""
        with self._lock:
            yield self._get_connection()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Execute statements inside an explicit IMMEDIATE SQLite transaction."""
        with self._lock:
            conn = self._get_connection()
            conn.execute("BEGIN IMMEDIATE;")
            try:
                yield conn
            except Exception:
                conn.execute("ROLLBACK;")
                raise
            else:
                conn.execute("COMMIT;")

    def initialize(self) -> int:
        """Create schema_migrations table and apply any pending migrations atomically."""
        with self.transaction() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version INTEGER PRIMARY KEY,
                    description TEXT NOT NULL,
                    applied_at TEXT NOT NULL
                );
                """
            )
            row = conn.execute(
                "SELECT COALESCE(MAX(version), 0) AS max_version FROM schema_migrations;"
            ).fetchone()
            current_version = int(row["max_version"]) if row else 0

            for version, description, sql_script in MIGRATIONS:
                if version > current_version:
                    # Execute statements individually inside our explicit transaction
                    for statement in [stmt.strip() for stmt in sql_script.split(";") if stmt.strip()]:
                        conn.execute(statement)
                    conn.execute(
                        "INSERT INTO schema_migrations (version, description, applied_at) VALUES (?, ?, ?);",
                        (version, description, utc_now_iso()),
                    )
                    conn.execute(f"PRAGMA user_version = {int(version)};")
                    current_version = version

        return current_version

    def get_schema_version(self) -> int:
        """Return the highest applied migration version."""
        with self.connection() as conn:
            row = conn.execute(
                "SELECT COALESCE(MAX(version), 0) AS max_version FROM schema_migrations;"
            ).fetchone()
            return int(row["max_version"]) if row else 0

    def ping(self) -> bool:
        """Verify database responsiveness."""
        with self.connection() as conn:
            row = conn.execute("SELECT 1 AS ok;").fetchone()
            return bool(row and row["ok"] == 1)

    def close(self) -> None:
        """Close the underlying SQLite connection gracefully on shutdown."""
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None
