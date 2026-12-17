"""Multi-dataset join relationship detection and cardinality risk classification."""

from __future__ import annotations

from difflib import SequenceMatcher

import pandas as pd

from app.core.exceptions import AppError
from app.core.ids import generate_id, utc_now_iso
from app.repositories.dataset_repo import DatasetRecord, DatasetRepository
from app.schemas.dataset import ColumnSchema
from app.schemas.relationship import (
    RelationshipCardinality,
    RelationshipPreviewResponse,
    RelationshipSchema,
)
from app.services.csv_ingestion import CsvIngestionService
from app.services.duckdb_engine import DuckDBEngine

_COMPATIBLE_TYPE_GROUPS: dict[str, str] = {
    "integer": "int_or_id",
    "string": "string_or_id",
    "date": "temporal",
    "datetime": "temporal",
}


def _are_types_compatible(left: ColumnSchema, right: ColumnSchema) -> bool:
    if left.logical_type == "boolean" or right.logical_type == "boolean":
        return False
    if left.logical_type == "float" or right.logical_type == "float":
        return False
    lg = _COMPATIBLE_TYPE_GROUPS.get(left.logical_type)
    rg = _COMPATIBLE_TYPE_GROUPS.get(right.logical_type)
    return lg is not None and lg == rg


def _name_similarity(left_name: str, right_name: str) -> float:
    l_norm = left_name.lower()
    r_norm = right_name.lower()
    if l_norm == r_norm:
        return 1.0
    if l_norm.endswith(f"_{r_norm}") or r_norm.endswith(f"_{l_norm}"):
        return 0.82
    return round(SequenceMatcher(None, l_norm, r_norm).ratio(), 3)


def _classify_cardinality(left_unique: float, right_unique: float) -> RelationshipCardinality:
    left_is_key = left_unique >= 0.99
    right_is_key = right_unique >= 0.99
    if left_is_key and right_is_key:
        return "one_to_one"
    if left_is_key and not right_is_key:
        return "one_to_many"
    if not left_is_key and right_is_key:
        return "many_to_one"
    return "many_to_many"


class RelationshipDetector:
    """Detects candidate join relationships across datasets inside the same session."""

    def __init__(
        self,
        dataset_repo: DatasetRepository,
        ingestion_service: CsvIngestionService,
    ) -> None:
        self._dataset_repo = dataset_repo
        self._ingestion = ingestion_service

    def evaluate_pair(
        self,
        *,
        session_id: str,
        left_record: DatasetRecord,
        left_col: ColumnSchema,
        left_series: pd.Series,
        right_record: DatasetRecord,
        right_col: ColumnSchema,
        right_series: pd.Series,
        manual_confirmed: bool | None = None,
    ) -> RelationshipSchema | None:
        """Compute join compatibility, overlap, cardinality, confidence, and risks for two columns."""
        if not _are_types_compatible(left_col, right_col):
            return None

        l_vals = left_series.dropna().astype(str).tolist()
        r_vals = right_series.dropna().astype(str).tolist()
        if not l_vals or not r_vals:
            return None

        l_set = set(l_vals)
        r_set = set(r_vals)
        overlap = l_set & r_set
        if not overlap:
            return None

        left_coverage = len(overlap) / len(l_set)
        right_coverage = len(overlap) / len(r_set)
        match_ratio = round(max(left_coverage, right_coverage), 4)
        min_coverage = min(left_coverage, right_coverage)

        left_uniq_ratio = len(l_set) / len(l_vals)
        right_uniq_ratio = len(r_set) / len(r_vals)
        cardinality = _classify_cardinality(left_uniq_ratio, right_uniq_ratio)
        name_sim = _name_similarity(left_col.column_name, right_col.column_name)

        is_key_like = (
            left_col.column_name == "id"
            or left_col.column_name.endswith(("_id", "_key", "_code"))
            or right_col.column_name == "id"
            or right_col.column_name.endswith(("_id", "_key", "_code"))
        )

        # Reject weak accidental matches during auto-detection
        if manual_confirmed is None:
            if name_sim < 0.75 and not (is_key_like and match_ratio >= 0.8):
                return None
            if match_ratio < 0.35:
                return None

        left_null_pct = left_col.missing_pct / 100.0
        right_null_pct = right_col.missing_pct / 100.0
        null_penalty = (left_null_pct + right_null_pct) * 0.25

        raw_conf = (
            0.35 * name_sim
            + 0.35 * match_ratio
            + 0.15 * min_coverage
            + (0.15 if cardinality != "many_to_many" else 0.0)
            - null_penalty
        )
        confidence_score = round(max(0.0, min(1.0, raw_conf)), 4)

        evidence = [
            f"Name similarity={name_sim:.2f} ('{left_col.column_name}' <-> '{right_col.column_name}').",
            f"Compatible logical types ({left_col.logical_type} <-> {right_col.logical_type}).",
            f"Value overlap: {len(overlap)} shared distinct values (max coverage {match_ratio * 100:.1f}%).",
            (
                f"Key uniqueness: {left_record.table_name}.{left_col.column_name}="
                f"{left_uniq_ratio * 100:.1f}%, "
                f"{right_record.table_name}.{right_col.column_name}={right_uniq_ratio * 100:.1f}%."
            ),
        ]

        join_risks: list[str] = []
        if cardinality == "many_to_many":
            join_risks.append(
                "Potential many-to-many join: neither column is unique and joining may multiply "
                "rows unexpectedly."
            )
        if left_col.missing_count > 0 or right_col.missing_count > 0:
            join_risks.append("Null values present on join key; inner joins will exclude null rows.")
        if not is_key_like and cardinality == "many_to_many":
            join_risks.append("Shared categorical/attribute column rather than explicit identifier key.")

        auto_confirm = (
            manual_confirmed
            if manual_confirmed is not None
            else (
                cardinality in ("one_to_one", "one_to_many", "many_to_one")
                and confidence_score >= 0.75
                and is_key_like
            )
        )

        return RelationshipSchema(
            relationship_id=generate_id("rel", 12),
            session_id=session_id,
            left_dataset_id=left_record.id,
            left_table=left_record.table_name,
            left_column=left_col.column_name,
            right_dataset_id=right_record.id,
            right_table=right_record.table_name,
            right_column=right_col.column_name,
            cardinality=cardinality,
            match_ratio=match_ratio,
            confidence_score=confidence_score,
            confirmed=bool(auto_confirm),
            evidence=evidence,
            join_risks=join_risks,
            created_at=utc_now_iso(),
        )

    def detect_for_session(self, session_id: str) -> list[RelationshipSchema]:
        """Scan all dataset pairs in the active session for candidate join relationships."""
        records = self._dataset_repo.list_by_session(session_id)
        if len(records) < 2:
            return []

        frames = {rec.id: self._ingestion.load_typed_dataframe(rec) for rec in records}
        cols_by_ds = {rec.id: self._dataset_repo.get_columns(session_id, rec.id) for rec in records}

        candidates: list[RelationshipSchema] = []
        for i in range(len(records)):
            for j in range(i + 1, len(records)):
                left_rec = records[i]
                right_rec = records[j]
                for lcol in cols_by_ds[left_rec.id]:
                    for rcol in cols_by_ds[right_rec.id]:
                        rel = self.evaluate_pair(
                            session_id=session_id,
                            left_record=left_rec,
                            left_col=lcol,
                            left_series=frames[left_rec.id][lcol.column_name],
                            right_record=right_rec,
                            right_col=rcol,
                            right_series=frames[right_rec.id][rcol.column_name],
                        )
                        if rel is not None:
                            candidates.append(rel)

        candidates.sort(key=lambda r: (r.confirmed, r.confidence_score), reverse=True)
        return candidates

    def preview_join(
        self,
        *,
        session_id: str,
        rel: RelationshipSchema,
        duckdb_engine: DuckDBEngine,
        limit: int = 25,
    ) -> RelationshipPreviewResponse:
        """Execute bounded read-only join preview & compute coverage/inflation diagnostics."""
        left_rec = self._dataset_repo.get(session_id, rel.left_dataset_id)
        right_rec = self._dataset_repo.get(session_id, rel.right_dataset_id)
        if left_rec is None or right_rec is None:
            raise AppError(
                status_code=404,
                code="DATASET_NOT_FOUND",
                message="Referenced join dataset was not found in the active session.",
            )

        left_df = self._ingestion.load_typed_dataframe(left_rec)
        right_df = self._ingestion.load_typed_dataframe(right_rec)
        left_cols = self._dataset_repo.get_columns(session_id, left_rec.id)
        right_cols = self._dataset_repo.get_columns(session_id, right_rec.id)

        l_series = left_df[rel.left_column].dropna().astype(str)
        r_series = right_df[rel.right_column].dropna().astype(str)
        l_distinct = set(l_series.tolist())
        r_distinct = set(r_series.tolist())
        unmatched_left = len(l_distinct - r_distinct)
        unmatched_right = len(r_distinct - l_distinct)
        dup_left = max(0, len(l_series) - len(l_distinct))
        dup_right = max(0, len(r_series) - len(r_distinct))

        # Bounded coverage SQL + preview SQL executed through SQLGlot + DuckDBEngine
        safe_limit = max(1, min(int(limit), 200))
        count_sql = (
            f"SELECT COUNT(*) AS matched_rows "
            f"FROM {rel.left_table} AS l "
            f"INNER JOIN {rel.right_table} AS r "
            f"ON l.{rel.left_column} = r.{rel.right_column}"
        )
        count_res = duckdb_engine.execute_query(session_id, count_sql)
        matched_rows = int(count_res.rows[0]["matched_rows"]) if count_res.rows else 0

        proj: list[str] = []
        used_aliases: set[str] = set()
        for col in left_cols[:6]:
            proj.append(f"l.{col.column_name}")
            used_aliases.add(col.column_name)
        for col in right_cols[:6]:
            if col.column_name in used_aliases:
                alias = f"{rel.right_table}_{col.column_name}"
                proj.append(f"r.{col.column_name} AS {alias}")
                used_aliases.add(alias)
            else:
                proj.append(f"r.{col.column_name}")
                used_aliases.add(col.column_name)

        preview_sql = (
            f"SELECT {', '.join(proj)} "
            f"FROM {rel.left_table} AS l "
            f"INNER JOIN {rel.right_table} AS r "
            f"ON l.{rel.left_column} = r.{rel.right_column} "
            f"LIMIT {safe_limit}"
        )
        preview_res = duckdb_engine.execute_query(session_id, preview_sql)

        mult_factor = round(matched_rows / max(left_rec.row_count, 1), 3)
        inflation_warning: str | None = None
        if rel.cardinality == "many_to_many" or mult_factor > 1.05 or dup_right > 0 and dup_left > 0:
            inflation_warning = (
                f"Joining multiplies left-table rows by {mult_factor}x ({matched_rows:,} joined rows vs "
                f"{left_rec.row_count:,} left rows). Aggregating sums after this join can inflate metrics."
            )
        elif (
            dup_right > 0
            and rel.cardinality in ("one_to_many", "many_to_one")
            and matched_rows > left_rec.row_count
        ):
            inflation_warning = (
                f"Right table contains {dup_right} duplicate key row(s); joined output "
                f"({matched_rows:,} rows) exceeds left table row count and may double-count measures."
            )

        return RelationshipPreviewResponse(
            relationship_id=rel.relationship_id,
            left_table=rel.left_table,
            left_column=rel.left_column,
            right_table=rel.right_table,
            right_column=rel.right_column,
            cardinality=rel.cardinality,
            confirmed=rel.confirmed,
            left_total_rows=left_rec.row_count,
            right_total_rows=right_rec.row_count,
            matched_joined_rows=matched_rows,
            unmatched_left_keys=unmatched_left,
            unmatched_right_keys=unmatched_right,
            duplicate_left_keys=dup_left,
            duplicate_right_keys=dup_right,
            row_multiplication_factor=mult_factor,
            aggregation_inflation_warning=inflation_warning,
            validated_sql=preview_res.validated_sql,
            columns=preview_res.columns,
            rows=preview_res.rows,
            truncated=matched_rows > len(preview_res.rows),
        )
