"""Streaming CSV ingestion, validation, schema inference, and atomic storage."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
from pathlib import Path
from typing import Any

import pandas as pd
from fastapi import UploadFile
from starlette.concurrency import run_in_threadpool

from app.core.config import Settings
from app.core.exceptions import AppError
from app.core.ids import generate_id, utc_now_iso
from app.repositories.dataset_repo import DatasetRecord, DatasetRepository
from app.schemas.dataset import DatasetPreviewResponse, DatasetSummary
from app.services.file_store import FileStore
from app.services.profiler import json_safe, profile_dataset
from app.services.schema_inference import (
    NULL_TOKENS,
    InferredColumnResult,
    build_typed_dataframe,
    infer_column,
    sanitize_identifier,
)

_COMMON_DELIMITERS = (",", ";", "\t", "|")
_STREAM_CHUNK_SIZE = 65_536


def _decode_csv_bytes(raw_bytes: bytes) -> tuple[str, str]:
    """Decode validated text bytes supporting UTF-8, UTF-8 BOM, and printable Latin-1."""
    if not raw_bytes or not raw_bytes.strip():
        raise AppError(status_code=400, code="INVALID_CSV", message="Uploaded CSV file is empty.")
    if b"\x00" in raw_bytes:
        raise AppError(
            status_code=400,
            code="INVALID_CSV",
            message="Binary content detected (NUL bytes are not allowed in CSV files).",
        )

    for encoding, label in (("utf-8-sig", "UTF-8/BOM"), ("utf-8", "UTF-8")):
        try:
            text = raw_bytes.decode(encoding)
            _assert_printable_text(text)
            return text, label
        except UnicodeDecodeError:
            continue

    # Fallback to Latin-1 only when content is overwhelmingly printable text
    text = raw_bytes.decode("latin-1")
    _assert_printable_text(text)
    return text, "Latin-1"


def _assert_printable_text(text: str) -> None:
    sample = text[:8192]
    control_chars = sum(1 for ch in sample if ord(ch) < 32 and ch not in ("\n", "\r", "\t"))
    if sample and (control_chars / len(sample)) > 0.02:
        raise AppError(
            status_code=400,
            code="INVALID_CSV",
            message="File contains non-printable binary control characters and was rejected.",
        )


def _detect_delimiter(text: str) -> str:
    sample_lines = [line for line in text.splitlines()[:20] if line.strip()]
    if not sample_lines:
        return ","

    best_delim = ","
    best_score = -1.0
    for delim in _COMMON_DELIMITERS:
        try:
            rows = list(csv.reader(sample_lines, delimiter=delim))
        except csv.Error:
            continue
        if not rows:
            continue
        widths = [len(r) for r in rows]
        if widths[0] <= 1:
            continue
        consistent = sum(1 for w in widths if w == widths[0]) / len(widths)
        score = consistent * 100.0 + min(widths[0], 50)
        if score > best_score:
            best_score = score
            best_delim = delim
    return best_delim


def _parse_and_validate_csv(
    text: str,
    delimiter: str,
    *,
    max_columns: int,
    max_rows: int,
) -> tuple[list[str], list[list[str]]]:
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    try:
        raw_headers = next(reader)
    except StopIteration as exc:
        raise AppError(status_code=400, code="INVALID_CSV", message="CSV header row is missing.") from exc
    except csv.Error as exc:
        raise AppError(status_code=400, code="INVALID_CSV", message=f"Malformed CSV header: {exc}") from exc

    if not raw_headers or all(not h.strip() for h in raw_headers):
        raise AppError(status_code=400, code="INVALID_CSV", message="CSV header row cannot be empty.")

    if len(raw_headers) > max_columns:
        raise AppError(
            status_code=400,
            code="INVALID_CSV",
            message=f"CSV has {len(raw_headers)} columns, exceeding limit of {max_columns}.",
        )

    headers = [h.strip() if h.strip() else f"column_{idx + 1}" for idx, h in enumerate(raw_headers)]
    expected_len = len(headers)

    rows: list[list[str]] = []
    try:
        for row_num, row in enumerate(reader, start=2):
            if not row or (len(row) == 1 and not row[0].strip()):
                continue
            if len(row) != expected_len:
                raise AppError(
                    status_code=400,
                    code="INVALID_CSV",
                    message=(
                        f"Malformed CSV at row {row_num}: expected {expected_len} column(s), "
                        f"found {len(row)}."
                    ),
                )
            if len(rows) >= max_rows:
                raise AppError(
                    status_code=413,
                    code="DATASET_TOO_LARGE",
                    message=f"CSV exceeds maximum allowed row count ({max_rows}).",
                )
            rows.append(row)
    except csv.Error as exc:
        raise AppError(
            status_code=400,
            code="INVALID_CSV",
            message=f"Malformed CSV row syntax: {exc}",
        ) from exc

    if not rows:
        raise AppError(
            status_code=400,
            code="INVALID_CSV",
            message="CSV contains a header row but zero data rows.",
        )

    return headers, rows


class CsvIngestionService:
    """Handles streamed CSV uploads, validation, schema inference, and loading."""

    def __init__(
        self,
        dataset_repo: DatasetRepository,
        file_store: FileStore,
        settings: Settings,
    ) -> None:
        self._repo = dataset_repo
        self._file_store = file_store
        self._settings = settings

    async def ingest_upload(self, session_id: str, upload: UploadFile) -> DatasetSummary:
        """Stream, validate, infer schema, profile, and atomically persist a single CSV."""
        safe_display_name = Path(upload.filename or "").name.strip()
        if not safe_display_name or not safe_display_name.lower().endswith(".csv"):
            raise AppError(
                status_code=400,
                code="INVALID_CSV",
                message="Only non-empty .csv filenames are accepted.",
            )

        existing_count = self._repo.count_by_session(session_id)
        if existing_count >= self._settings.max_files_per_session:
            raise AppError(
                status_code=400,
                code="SESSION_FILE_LIMIT_REACHED",
                message=(
                    f"Session already has {existing_count} dataset(s) "
                    f"(limit: {self._settings.max_files_per_session})."
                ),
            )

        dataset_id = generate_id("ds", 12)
        tmp_path = self._file_store.temp_file_path(session_id, dataset_id)
        final_path = self._file_store.dataset_file_path(session_id, dataset_id)
        max_bytes = self._settings.max_upload_size_mb * 1024 * 1024

        hasher = hashlib.sha256()
        total_bytes = 0
        chunks: list[bytes] = []

        try:
            with tmp_path.open("wb") as out_file:
                while True:
                    chunk = await upload.read(_STREAM_CHUNK_SIZE)
                    if not chunk:
                        break
                    total_bytes += len(chunk)
                    if total_bytes > max_bytes:
                        raise AppError(
                            status_code=413,
                            code="FILE_TOO_LARGE",
                            message=(
                                f"File '{safe_display_name}' exceeds maximum size limit of "
                                f"{self._settings.max_upload_size_mb} MB."
                            ),
                        )
                    if b"\x00" in chunk:
                        raise AppError(
                            status_code=400,
                            code="INVALID_CSV",
                            message="Binary content detected during upload stream.",
                        )
                    hasher.update(chunk)
                    out_file.write(chunk)
                    chunks.append(chunk)

            raw_bytes = b"".join(chunks)
            sha256_hex = hasher.hexdigest()

            return await run_in_threadpool(
                self._process_and_persist_sync,
                session_id=session_id,
                dataset_id=dataset_id,
                safe_display_name=safe_display_name,
                raw_bytes=raw_bytes,
                sha256_hex=sha256_hex,
                total_bytes=total_bytes,
                tmp_path=tmp_path,
                final_path=final_path,
            )
        except Exception:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
            if final_path.exists():
                final_path.unlink(missing_ok=True)
            raise

    def _process_and_persist_sync(
        self,
        *,
        session_id: str,
        dataset_id: str,
        safe_display_name: str,
        raw_bytes: bytes,
        sha256_hex: str,
        total_bytes: int,
        tmp_path: Path,
        final_path: Path,
    ) -> DatasetSummary:
        """CPU-bound CSV parsing, schema inference, profiling, and atomic DB/file commit."""
        duplicate = self._repo.find_by_sha256(session_id, sha256_hex)
        if duplicate is not None:
            raise AppError(
                status_code=409,
                code="DUPLICATE_DATASET",
                message=(
                    f"Identical dataset content already exists in this session as "
                    f"table '{duplicate.table_name}'."
                ),
            )

        text, encoding_label = _decode_csv_bytes(raw_bytes)
        delimiter = _detect_delimiter(text)
        headers, rows = _parse_and_validate_csv(
            text,
            delimiter,
            max_columns=self._settings.max_upload_columns,
            max_rows=self._settings.max_upload_rows,
        )

        existing_tables = self._repo.list_table_names(session_id)
        stem = Path(safe_display_name).stem
        table_name = sanitize_identifier(
            stem,
            fallback_prefix="dataset",
            keyword_suffix="_tbl",
            existing=existing_tables,
        )

        used_col_names: set[str] = set()
        inferred_results: list[InferredColumnResult] = []
        for idx, raw_header in enumerate(headers):
            safe_col = sanitize_identifier(
                raw_header,
                fallback_prefix="col",
                keyword_suffix="_col",
                existing=used_col_names,
            )
            col_values = [rows[r][idx] for r in range(len(rows))]
            inferred_results.append(
                infer_column(
                    ordinal_position=idx,
                    raw_name=raw_header,
                    sanitized_name=safe_col,
                    raw_values=col_values,
                )
            )

        typed_df = build_typed_dataframe(rows, inferred_results)
        delim_label = "TAB" if delimiter == "\t" else delimiter
        normalization_notes = [
            f"Decoded source text as {encoding_label} using delimiter '{delim_label}'.",
            (
                "Standard missing tokens ('', NULL, N/A, NA, NaN, None) normalized to null "
                "without altering non-null values."
            ),
            "Leading-zero numeric strings and ambiguous DD/MM vs MM/DD dates preserved as VARCHAR.",
        ]
        if table_name != stem:
            normalization_notes.append(f"Table identifier sanitized to '{table_name}'.")
        renamed = [
            f"'{r.schema.original_name}' -> '{r.schema.column_name}'"
            for r in inferred_results
            if r.schema.original_name != r.schema.column_name
        ]
        if renamed:
            normalization_notes.append(f"Column identifiers normalized: {', '.join(renamed[:8])}.")

        profiling = profile_dataset(
            dataset_id=dataset_id,
            table_name=table_name,
            df=typed_df,
            inferred_results=inferred_results,
            normalization_notes=normalization_notes,
        )

        normalized_csv_buf = io.StringIO()
        writer = csv.writer(normalized_csv_buf)
        writer.writerow(headers)
        writer.writerows(rows)
        tmp_path.write_text(normalized_csv_buf.getvalue(), encoding="utf-8", newline="")
        os.replace(tmp_path, final_path)

        col_schemas = [r.schema for r in inferred_results]
        col_date_formats = {r.schema.column_name: r.date_format for r in inferred_results}
        created_at = utc_now_iso()
        record = DatasetRecord(
            id=dataset_id,
            session_id=session_id,
            original_filename=safe_display_name,
            table_name=table_name,
            file_path=str(final_path),
            sha256=sha256_hex,
            row_count=len(rows),
            column_count=len(headers),
            file_size_bytes=total_bytes,
            quality_score=profiling.quality_report.quality_score,
            missing_value_count=profiling.missing_value_count,
            duplicate_row_count=profiling.duplicate_row_count,
            processing_status="ready",
            profile_json=profiling.profile.model_dump_json(),
            quality_report_json=profiling.quality_report.model_dump_json(),
            normalization_notes_json=json.dumps(normalization_notes),
            suggested_questions_json=json.dumps(profiling.suggested_questions),
            created_at=created_at,
        )
        self._repo.create(
            record=record,
            columns=col_schemas,
            column_date_formats=col_date_formats,
        )

        preview_rows = self._rows_to_dicts(headers, rows[:10], inferred_results)
        return self._repo.to_summary(record, col_schemas, preview_rows=preview_rows)

    def load_typed_dataframe(self, record: DatasetRecord) -> pd.DataFrame:
        """Load stored dataset CSV using persisted column types for DuckDB registration."""
        columns = self._repo.get_columns(record.session_id, record.id)
        date_formats = self._repo.get_column_date_formats(record.session_id, record.id)
        csv_path = Path(record.file_path)
        with csv_path.open("r", encoding="utf-8", newline="") as fh:
            reader = csv.reader(fh)
            _ = next(reader, None)
            rows = list(reader)

        inferred_stubs: list[InferredColumnResult] = [
            InferredColumnResult(
                schema=col,
                date_format=(
                    date_formats.get(col.column_name) or ("%Y-%m-%d" if col.logical_type == "date" else None)
                ),
            )
            for col in columns
        ]
        return build_typed_dataframe(rows, inferred_stubs)

    def get_preview(
        self,
        record: DatasetRecord,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> DatasetPreviewResponse:
        """Return paginated preview rows preserving original column display names."""
        columns = self._repo.get_columns(record.session_id, record.id)
        display_headers = [c.original_name for c in columns]

        csv_path = Path(record.file_path)
        sliced_rows: list[list[str]] = []
        with csv_path.open("r", encoding="utf-8", newline="") as fh:
            reader = csv.reader(fh)
            _ = next(reader, None)
            for idx, row in enumerate(reader):
                if idx < offset:
                    continue
                if len(sliced_rows) >= limit:
                    break
                sliced_rows.append(row)

        inferred_stubs = [InferredColumnResult(schema=c) for c in columns]
        dict_rows = self._rows_to_dicts(display_headers, sliced_rows, inferred_stubs)
        return DatasetPreviewResponse(
            dataset_id=record.id,
            table_name=record.table_name,
            columns=display_headers,
            rows=dict_rows,
            total_rows=record.row_count,
            limit=limit,
            offset=offset,
        )

    @staticmethod
    def _rows_to_dicts(
        display_headers: list[str],
        rows: list[list[str]],
        inferred_results: list[InferredColumnResult],
    ) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for row in rows:
            item: dict[str, Any] = {}
            for idx, header in enumerate(display_headers):
                raw_val = row[idx].strip()
                if raw_val in NULL_TOKENS:
                    item[header] = None
                    continue
                ltype = inferred_results[idx].schema.logical_type
                if ltype == "integer":
                    item[header] = int(raw_val)
                elif ltype == "float":
                    item[header] = json_safe(float(raw_val))
                elif ltype == "boolean":
                    item[header] = raw_val.lower() in {"true", "yes", "1"}
                else:
                    item[header] = raw_val
            result.append(item)
        return result
