"""Tests for SQLite schema initialization, versioning, transactions, and foreign keys."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.ids import utc_after_hours_iso, utc_now_iso
from app.repositories.sqlite_db import SQLiteDatabase


def test_sqlite_initializes_schema_and_version(tmp_path: Path) -> None:
    db = SQLiteDatabase(tmp_path / "datalens.db")
    version = db.initialize()
    assert version == 4
    assert db.get_schema_version() == 4
    assert db.ping() is True

    expected_tables = {
        "schema_migrations",
        "sessions",
        "datasets",
        "dataset_columns",
        "dataset_relationships",
        "messages",
        "analysis_runs",
        "query_cache",
        "dashboards",
        "reports",
    }
    with db.connection() as conn:
        rows = conn.execute("SELECT name FROM sqlite_master WHERE type='table';").fetchall()
        table_names = {row["name"] for row in rows}
        assert expected_tables.issubset(table_names)

        # Idempotent re-initialization keeps version 4
        assert db.initialize() == 4
    db.close()


def test_sqlite_migrates_v1_database_non_destructively(tmp_path: Path) -> None:
    from app.repositories.sqlite_db import SCHEMA_V1_SQL

    db_file = tmp_path / "legacy_v1.db"
    db = SQLiteDatabase(db_file)
    now = utc_now_iso()
    expires = utc_after_hours_iso(24)

    with db.transaction() as conn:
        conn.execute(
            "CREATE TABLE schema_migrations ("
            "version INTEGER PRIMARY KEY, description TEXT NOT NULL, applied_at TEXT NOT NULL);"
        )
        for stmt in [s.strip() for s in SCHEMA_V1_SQL.split(";") if s.strip()]:
            conn.execute(stmt)
        conn.execute("INSERT INTO schema_migrations VALUES (1, 'v1', ?);", (now,))
        conn.execute(
            "INSERT INTO sessions (id, created_at, updated_at, expires_at) VALUES (?, ?, ?, ?);",
            ("sess_0123456789abcdef0123456789abcdef", now, now, expires),
        )
    db.close()

    upgraded = SQLiteDatabase(db_file)
    assert upgraded.initialize() == 4
    with upgraded.connection() as conn:
        kept = conn.execute(
            "SELECT id FROM sessions WHERE id = ?;",
            ("sess_0123456789abcdef0123456789abcdef",),
        ).fetchone()
        assert kept is not None
        cols = {row["name"] for row in conn.execute("PRAGMA table_info(datasets);").fetchall()}
        assert {"missing_value_count", "duplicate_row_count", "quality_report_json"}.issubset(cols)
        run_cols = {row["name"] for row in conn.execute("PRAGMA table_info(analysis_runs);").fetchall()}
        assert {"dataset_ids_json", "retry_count", "response_json", "invalidated"}.issubset(run_cols)
    upgraded.close()


def test_sqlite_migrates_v2_to_v3_non_destructively(tmp_path: Path) -> None:
    from app.repositories.sqlite_db import SCHEMA_V1_SQL, SCHEMA_V2_SQL

    db_file = tmp_path / "legacy_v2.db"
    db = SQLiteDatabase(db_file)
    now = utc_now_iso()
    expires = utc_after_hours_iso(24)

    with db.transaction() as conn:
        conn.execute(
            "CREATE TABLE schema_migrations ("
            "version INTEGER PRIMARY KEY, description TEXT NOT NULL, applied_at TEXT NOT NULL);"
        )
        for sql_block in (SCHEMA_V1_SQL, SCHEMA_V2_SQL):
            for stmt in [s.strip() for s in sql_block.split(";") if s.strip()]:
                conn.execute(stmt)
        conn.execute("INSERT INTO schema_migrations VALUES (1, 'v1', ?);", (now,))
        conn.execute("INSERT INTO schema_migrations VALUES (2, 'v2', ?);", (now,))
        conn.execute(
            "INSERT INTO sessions (id, created_at, updated_at, expires_at) VALUES (?, ?, ?, ?);",
            ("sess_v2legacy0123456789abcdef012345", now, now, expires),
        )
        conn.execute(
            "INSERT INTO analysis_runs (id, session_id, intent, status, created_at) VALUES (?, ?, ?, ?, ?);",
            ("anl_v2row", "sess_v2legacy0123456789abcdef012345", "ranking", "succeeded", now),
        )
    db.close()

    upgraded = SQLiteDatabase(db_file)
    assert upgraded.initialize() == 4
    with upgraded.connection() as conn:
        run_row = conn.execute(
            "SELECT intent, invalidated FROM analysis_runs WHERE id = ?;", ("anl_v2row",)
        ).fetchone()
        assert run_row is not None
        assert run_row["intent"] == "ranking"
        assert run_row["invalidated"] == 0
    upgraded.close()


def test_transaction_rolls_back_on_exception(tmp_path: Path) -> None:
    db = SQLiteDatabase(tmp_path / "tx.db")
    db.initialize()
    now = utc_now_iso()
    expires = utc_after_hours_iso(24)

    with pytest.raises(RuntimeError), db.transaction() as conn:
        conn.execute(
            "INSERT INTO sessions (id, created_at, updated_at, expires_at) VALUES (?, ?, ?, ?);",
            ("sess_rollback", now, now, expires),
        )
        raise RuntimeError("Force rollback")

    with db.connection() as conn:
        row = conn.execute("SELECT id FROM sessions WHERE id = ?;", ("sess_rollback",)).fetchone()
        assert row is None
    db.close()


def test_cascade_delete_removes_child_records(tmp_path: Path) -> None:
    db = SQLiteDatabase(tmp_path / "cascade.db")
    db.initialize()
    now = utc_now_iso()
    expires = utc_after_hours_iso(24)

    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO sessions (id, created_at, updated_at, expires_at) VALUES (?, ?, ?, ?);",
            ("sess_1", now, now, expires),
        )
        conn.execute(
            """
            INSERT INTO datasets (
                id, session_id, original_filename, table_name, file_path,
                sha256, row_count, column_count, file_size_bytes, quality_score, profile_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            ("ds_1", "sess_1", "sales.csv", "sales", "/tmp/ds_1.csv", "abc", 10, 2, 100, 99.0, "{}", now),
        )
        conn.execute(
            """
            INSERT INTO dataset_columns (
                id, dataset_id, ordinal_position, raw_name, sanitized_name,
                inferred_type, nullable, null_count, unique_count, stats_json, sample_values_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            ("col_1", "ds_1", 0, "Region", "region", "categorical", 0, 0, 4, "{}", "[]"),
        )
        conn.execute(
            "INSERT INTO messages (id, session_id, role, content, created_at) VALUES (?, ?, ?, ?, ?);",
            ("msg_1", "sess_1", "user", "Hello", now),
        )
        conn.execute(
            """
            INSERT INTO analysis_runs (id, session_id, message_id, intent, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?);
            """,
            ("run_1", "sess_1", "msg_1", "sql_analytics", "succeeded", now),
        )

        conn.execute("DELETE FROM sessions WHERE id = ?;", ("sess_1",))

        for table in ("datasets", "dataset_columns", "messages", "analysis_runs"):
            count = conn.execute(f"SELECT COUNT(*) AS cnt FROM {table};").fetchone()["cnt"]
            assert count == 0
    db.close()
