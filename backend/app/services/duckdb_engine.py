"""Isolated, ephemeral read-only DuckDB analytical execution engine."""

from __future__ import annotations

import contextlib
import logging
import re
import threading
import time
from typing import Any

import duckdb

from app.core.config import Settings
from app.core.exceptions import AppError
from app.core.ids import generate_id
from app.repositories.dataset_repo import DatasetRepository
from app.repositories.relationship_repo import RelationshipRepository
from app.schemas.analysis import SqlExecuteResponse
from app.services.cache_service import CacheService
from app.services.csv_ingestion import CsvIngestionService
from app.services.profiler import json_safe
from app.services.sql_validator import validate_readonly_sql

logger = logging.getLogger(__name__)
_MEM_LIMIT_RE = re.compile(r"^[0-9]+(MB|GB|MiB|GiB)$", re.IGNORECASE)


class DuckDBEngine:
    """Executes SQLGlot-validated queries inside per-execution locked :memory: DuckDB connections."""

    def __init__(
        self,
        dataset_repo: DatasetRepository,
        ingestion_service: CsvIngestionService,
        settings: Settings,
        cache_service: CacheService | None = None,
        relationship_repo: RelationshipRepository | None = None,
    ) -> None:
        self._dataset_repo = dataset_repo
        self._ingestion = ingestion_service
        self._settings = settings
        self._cache = cache_service
        self._rel_repo = relationship_repo

    def execute_query(
        self,
        session_id: str,
        sql: str,
        *,
        skip_cache: bool = False,
        cache_params: dict[str, Any] | None = None,
    ) -> SqlExecuteResponse:
        """Validate SQL, load session datasets into ephemeral DuckDB, lock down, and run."""
        records = self._dataset_repo.list_by_session(session_id)
        if not records:
            raise AppError(
                status_code=400,
                code="NO_DATASETS_IN_SESSION",
                message="Upload at least one CSV dataset before executing analytical SQL.",
            )

        authorized_tables = {rec.table_name for rec in records}
        validation = validate_readonly_sql(
            sql,
            authorized_tables=authorized_tables,
            max_query_rows=self._settings.max_query_rows,
        )
        assert validation.normalized_sql is not None

        referenced = set(validation.referenced_tables)
        target_records = [r for r in records if r.table_name in referenced] if referenced else records
        cache_key: str | None = None
        ds_hashes: str = ""
        if self._cache is not None and not skip_cache:
            rels = self._rel_repo.list_by_session(session_id) if self._rel_repo is not None else []
            rel_fps = [
                f"{r.relationship_id}:{r.left_table}.{r.left_column}={r.right_table}.{r.right_column}:{int(r.confirmed)}"
                for r in rels
            ]
            cache_key, ds_hashes = self._cache.build_cache_key(
                session_id=session_id,
                dataset_fingerprints=[(r.id, r.sha256) for r in target_records],
                relationship_fingerprints=rel_fps,
                normalized_sql=validation.normalized_sql,
                max_query_rows=self._settings.max_query_rows,
                parameters=cache_params,
            )
            hit = self._cache.get(session_id, cache_key)
            if hit is not None:
                logger.info(
                    "Analytical query cache hit",
                    extra={"cache_hit": True, "cache_key_prefix": cache_key[:12]},
                )
                return hit

        execution_id = generate_id("exec", 12)
        started = time.perf_counter()

        con = duckdb.connect(database=":memory:")
        timed_out = threading.Event()

        def _interrupt_query() -> None:
            timed_out.set()
            with contextlib.suppress(Exception):
                con.interrupt()

        timer = threading.Timer(float(self._settings.query_timeout_seconds), _interrupt_query)

        try:
            # Phase A: Trusted application-controlled loading of authorized session tables only
            for rec in target_records:
                df = self._ingestion.load_typed_dataframe(rec)
                tmp_view = f"_load_{rec.table_name}"
                con.register(tmp_view, df)
                con.execute(f'CREATE TABLE "{rec.table_name}" AS SELECT * FROM "{tmp_view}";')
                con.unregister(tmp_view)

            # Phase B: Lock down DuckDB configuration before executing query SQL
            mem_limit = (
                self._settings.duckdb_memory_limit
                if _MEM_LIMIT_RE.match(self._settings.duckdb_memory_limit)
                else "512MB"
            )
            con.execute("SET enable_external_access = false;")
            con.execute("SET allow_unsigned_extensions = false;")
            con.execute("SET autoinstall_known_extensions = false;")
            con.execute("SET autoload_known_extensions = false;")
            con.execute(f"SET memory_limit = '{mem_limit}';")
            con.execute(f"SET threads = {int(self._settings.duckdb_threads)};")
            con.execute("SET lock_configuration = true;")

            timer.start()
            cursor = con.execute(validation.normalized_sql)
            raw_rows = cursor.fetchall()
            description = cursor.description or []
            columns = [str(col[0]) for col in description]
            column_types = [
                str(col[1]) if len(col) > 1 and col[1] is not None else "UNKNOWN" for col in description
            ]
        except duckdb.InterruptException as exc:
            raise AppError(
                status_code=504,
                code="QUERY_TIMEOUT",
                message=(
                    f"Analytical query exceeded the {self._settings.query_timeout_seconds}s timeout limit."
                ),
            ) from exc
        except duckdb.Error as exc:
            if timed_out.is_set():
                raise AppError(
                    status_code=504,
                    code="QUERY_TIMEOUT",
                    message=(
                        f"Analytical query exceeded the {self._settings.query_timeout_seconds}s "
                        "timeout limit."
                    ),
                ) from exc
            raise AppError(
                status_code=400,
                code="SQL_EXECUTION_ERROR",
                message=f"Analytical query failed during execution: {exc}",
            ) from exc
        finally:
            timer.cancel()
            try:
                con.close()
            except Exception:
                logger.warning("Failed to close ephemeral DuckDB connection cleanly")

        duration_ms = round((time.perf_counter() - started) * 1000)
        formatted_rows: list[dict[str, Any]] = [
            {columns[i]: json_safe(row[i]) for i in range(len(columns))} for row in raw_rows
        ]
        applied_limit = validation.applied_limit or self._settings.max_query_rows
        truncated = len(formatted_rows) >= applied_limit
        warnings = list(validation.warnings)
        if truncated:
            warnings.append(f"Result reached limit of {applied_limit} row(s) and may be truncated.")

        response = SqlExecuteResponse(
            execution_id=execution_id,
            validated_sql=validation.normalized_sql,
            columns=columns,
            column_types=column_types,
            rows=formatted_rows,
            returned_row_count=len(formatted_rows),
            truncated=truncated,
            execution_ms=duration_ms,
            referenced_datasets=validation.referenced_tables,
            warnings=warnings,
            cache_hit=False,
            cache_key_prefix=cache_key[:12] if cache_key else None,
        )
        if self._cache is not None and cache_key is not None and not skip_cache:
            self._cache.put(
                session_id=session_id,
                cache_key=cache_key,
                dataset_hashes=ds_hashes,
                normalized_sql=validation.normalized_sql,
                response=response,
            )
        return response
