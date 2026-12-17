"""Deterministic CSV schema inference and SQL identifier sanitization."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import pandas as pd

from app.core.ids import generate_id
from app.schemas.dataset import ColumnClassification, ColumnSchema, LogicalType

SQL_RESERVED_KEYWORDS = frozenset(
    {
        "all",
        "alter",
        "and",
        "as",
        "asc",
        "between",
        "by",
        "case",
        "cast",
        "check",
        "column",
        "constraint",
        "create",
        "cross",
        "current_date",
        "current_time",
        "current_timestamp",
        "date",
        "default",
        "delete",
        "desc",
        "distinct",
        "drop",
        "else",
        "end",
        "exists",
        "false",
        "for",
        "foreign",
        "from",
        "full",
        "group",
        "having",
        "in",
        "index",
        "inner",
        "insert",
        "into",
        "is",
        "join",
        "key",
        "left",
        "like",
        "limit",
        "not",
        "null",
        "on",
        "or",
        "order",
        "outer",
        "primary",
        "references",
        "right",
        "select",
        "set",
        "table",
        "then",
        "time",
        "timestamp",
        "to",
        "true",
        "union",
        "unique",
        "update",
        "user",
        "using",
        "values",
        "when",
        "where",
        "with",
    }
)

NULL_TOKENS = frozenset({"", "NULL", "null", "N/A", "n/a", "NA", "na", "NaN", "nan", "None", "none"})

_INT_RE = re.compile(r"^[+-]?[0-9]+$")
_FLOAT_RE = re.compile(r"^[+-]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?$")
_LEADING_ZERO_ID_RE = re.compile(r"^0[0-9]+$")
_ISO_DATE_RE = re.compile(r"^\d{4}[-/]\d{2}[-/]\d{2}$")
_ISO_DATETIME_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?$"
)
_SLASH_DATE_RE = re.compile(r"^(\d{1,2})[/-](\d{1,2})[/-](\d{4})$")
_BOOL_ALPHA = frozenset({"true", "false", "yes", "no"})
_BOOL_ALL = frozenset({"true", "false", "yes", "no", "0", "1"})


def sanitize_identifier(
    raw: str,
    *,
    fallback_prefix: str = "col",
    keyword_suffix: str = "_col",
    existing: set[str] | None = None,
) -> str:
    """Convert an arbitrary header or filename stem into a deterministic safe SQL identifier."""
    ascii_text = unicodedata.normalize("NFKD", raw).encode("ascii", "ignore").decode("ascii")
    cleaned = re.sub(r"[^a-zA-Z0-9_]+", "_", ascii_text).strip("_").lower()
    if not cleaned or cleaned[0].isdigit():
        cleaned = f"{fallback_prefix}_{cleaned}" if cleaned else fallback_prefix
    cleaned = cleaned[:58].rstrip("_") or fallback_prefix

    if cleaned in SQL_RESERVED_KEYWORDS:
        cleaned = f"{cleaned}{keyword_suffix}"

    if existing is not None:
        base = cleaned
        suffix = 2
        while cleaned in existing:
            cleaned = f"{base[:54]}_{suffix}"
            suffix += 1
        existing.add(cleaned)

    return cleaned


def _clean_sample(value: str) -> str:
    stripped = re.sub(r"[\x00-\x1f\x7f]", " ", value).strip()
    return stripped[:45] + "..." if len(stripped) > 48 else stripped


def _try_parse_date(value: str, fmt: str) -> bool:
    try:
        datetime.strptime(value, fmt)
        return True
    except ValueError:
        return False


def _analyze_date_candidates(
    values: list[str],
) -> tuple[LogicalType | None, float | None, bool, str | None]:
    """Check whether string values represent unambiguous dates/datetimes or ambiguous DD/MM vs MM/DD."""
    if not values:
        return None, None, False, None

    iso_dt_hits = sum(1 for v in values if _ISO_DATETIME_RE.match(v))
    if iso_dt_hits == len(values):
        return "datetime", 1.0, False, "iso_datetime"

    iso_date_hits = sum(1 for v in values if _ISO_DATE_RE.match(v))
    if iso_date_hits / len(values) >= 0.8:
        valid_hits = sum(1 for v in values if _try_parse_date(v.replace("/", "-"), "%Y-%m-%d"))
        confidence = round(valid_hits / len(values), 4)
        if valid_hits == len(values):
            return "date", 1.0, False, "%Y-%m-%d"
        if valid_hits / len(values) >= 0.8:
            return "mixed", confidence, False, "%Y-%m-%d"

    slash_matches = [_SLASH_DATE_RE.match(v) for v in values]
    if all(m is not None for m in slash_matches):
        first_parts = [int(m.group(1)) for m in slash_matches if m is not None]
        second_parts = [int(m.group(2)) for m in slash_matches if m is not None]
        first_gt_12 = any(p > 12 for p in first_parts)
        second_gt_12 = any(p > 12 for p in second_parts)

        if first_gt_12 and not second_gt_12:
            fmt = "%d/%m/%Y" if "/" in values[0] else "%d-%m-%Y"
            valid_hits = sum(1 for v in values if _try_parse_date(v, fmt))
            if valid_hits == len(values):
                return "date", 1.0, False, fmt
            return "mixed", round(valid_hits / len(values), 4), False, fmt

        if second_gt_12 and not first_gt_12:
            fmt = "%m/%d/%Y" if "/" in values[0] else "%m-%d-%Y"
            valid_hits = sum(1 for v in values if _try_parse_date(v, fmt))
            if valid_hits == len(values):
                return "date", 1.0, False, fmt
            return "mixed", round(valid_hits / len(values), 4), False, fmt

        if not first_gt_12 and not second_gt_12:
            # Cannot disambiguate DD/MM vs MM/DD safely
            return "string", 0.5, True, None

    return None, None, False, None


@dataclass(frozen=True, slots=True)
class InferredColumnResult:
    """Inferred column schema paired with parsed format hints."""

    schema: ColumnSchema
    date_format: str | None = None
    invalid_numeric_count: int = 0
    invalid_date_count: int = 0
    inconsistent_format_count: int = 0


def infer_column(
    *,
    ordinal_position: int,
    raw_name: str,
    sanitized_name: str,
    raw_values: list[str | None],
) -> InferredColumnResult:
    """Infer logical/physical type and quality hints from raw column strings."""
    total_rows = len(raw_values)
    cleaned_values: list[str | None] = []
    for val in raw_values:
        if val is None:
            cleaned_values.append(None)
        else:
            s = val.strip()
            cleaned_values.append(None if s in NULL_TOKENS else s)

    non_null = [v for v in cleaned_values if v is not None]
    missing_count = total_rows - len(non_null)
    missing_pct = round((missing_count / total_rows) * 100.0, 2) if total_rows else 0.0
    unique_non_null = list(dict.fromkeys(non_null))
    unique_count = len(unique_non_null)
    samples = [_clean_sample(v) for v in unique_non_null[:5]]
    nullable = missing_count > 0

    if not non_null:
        return InferredColumnResult(
            schema=ColumnSchema(
                column_id=generate_id("col", 12),
                ordinal_position=ordinal_position,
                original_name=raw_name,
                column_name=sanitized_name,
                logical_type="unknown",
                physical_type="VARCHAR",
                classification="unknown",
                nullable=True,
                missing_count=missing_count,
                missing_pct=missing_pct,
                unique_count=0,
                sample_values=[],
            )
        )

    lowered = [v.lower() for v in non_null]
    if all(v in _BOOL_ALL for v in lowered) and any(v in _BOOL_ALPHA for v in lowered):
        return InferredColumnResult(
            schema=ColumnSchema(
                column_id=generate_id("col", 12),
                ordinal_position=ordinal_position,
                original_name=raw_name,
                column_name=sanitized_name,
                logical_type="boolean",
                physical_type="BOOLEAN",
                classification="boolean",
                nullable=nullable,
                missing_count=missing_count,
                missing_pct=missing_pct,
                unique_count=unique_count,
                sample_values=samples,
            )
        )

    # Protect leading-zero identifiers (e.g. postal codes "02139", IDs "0042")
    has_leading_zeros = any(_LEADING_ZERO_ID_RE.match(v) for v in non_null)
    if has_leading_zeros:
        uniqueness_ratio = unique_count / len(non_null)
        is_id = (
            uniqueness_ratio >= 0.85
            or sanitized_name == "id"
            or sanitized_name.endswith(("_id", "_code", "postal_code", "zip", "zip_code"))
        )
        classification: ColumnClassification = "identifier" if is_id else "categorical"
        return InferredColumnResult(
            schema=ColumnSchema(
                column_id=generate_id("col", 12),
                ordinal_position=ordinal_position,
                original_name=raw_name,
                column_name=sanitized_name,
                logical_type="string",
                physical_type="VARCHAR",
                classification=classification,
                nullable=nullable,
                missing_count=missing_count,
                missing_pct=missing_pct,
                unique_count=unique_count,
                sample_values=samples,
            )
        )

    int_hits = sum(1 for v in non_null if _INT_RE.match(v))
    float_hits = sum(1 for v in non_null if _FLOAT_RE.match(v))

    if int_hits == len(non_null):
        uniqueness_ratio = unique_count / len(non_null)
        is_id = uniqueness_ratio >= 0.95 and (sanitized_name == "id" or sanitized_name.endswith("_id"))
        return InferredColumnResult(
            schema=ColumnSchema(
                column_id=generate_id("col", 12),
                ordinal_position=ordinal_position,
                original_name=raw_name,
                column_name=sanitized_name,
                logical_type="integer",
                physical_type="BIGINT",
                classification="identifier" if is_id else "numeric",
                nullable=nullable,
                missing_count=missing_count,
                missing_pct=missing_pct,
                unique_count=unique_count,
                sample_values=samples,
            )
        )

    if float_hits == len(non_null):
        return InferredColumnResult(
            schema=ColumnSchema(
                column_id=generate_id("col", 12),
                ordinal_position=ordinal_position,
                original_name=raw_name,
                column_name=sanitized_name,
                logical_type="float",
                physical_type="DOUBLE",
                classification="numeric",
                nullable=nullable,
                missing_count=missing_count,
                missing_pct=missing_pct,
                unique_count=unique_count,
                sample_values=samples,
            )
        )

    if float_hits > 0 and float_hits < len(non_null):
        invalid_num = len(non_null) - float_hits
        return InferredColumnResult(
            schema=ColumnSchema(
                column_id=generate_id("col", 12),
                ordinal_position=ordinal_position,
                original_name=raw_name,
                column_name=sanitized_name,
                logical_type="mixed",
                physical_type="VARCHAR",
                classification="categorical",
                nullable=nullable,
                missing_count=missing_count,
                missing_pct=missing_pct,
                unique_count=unique_count,
                sample_values=samples,
            ),
            invalid_numeric_count=invalid_num,
        )

    date_type, date_conf, ambiguous, date_fmt = _analyze_date_candidates(non_null)
    if date_type is not None:
        if date_type == "date":
            return InferredColumnResult(
                schema=ColumnSchema(
                    column_id=generate_id("col", 12),
                    ordinal_position=ordinal_position,
                    original_name=raw_name,
                    column_name=sanitized_name,
                    logical_type="date",
                    physical_type="DATE",
                    classification="temporal",
                    nullable=nullable,
                    missing_count=missing_count,
                    missing_pct=missing_pct,
                    unique_count=unique_count,
                    sample_values=samples,
                    date_parsing_confidence=date_conf,
                    ambiguous_date_format=False,
                ),
                date_format=date_fmt,
            )
        if date_type == "datetime":
            return InferredColumnResult(
                schema=ColumnSchema(
                    column_id=generate_id("col", 12),
                    ordinal_position=ordinal_position,
                    original_name=raw_name,
                    column_name=sanitized_name,
                    logical_type="datetime",
                    physical_type="TIMESTAMP",
                    classification="temporal",
                    nullable=nullable,
                    missing_count=missing_count,
                    missing_pct=missing_pct,
                    unique_count=unique_count,
                    sample_values=samples,
                    date_parsing_confidence=date_conf,
                    ambiguous_date_format=False,
                ),
                date_format=date_fmt,
            )
        if date_type == "mixed":
            invalid_dates = len(non_null) - round((date_conf or 0.0) * len(non_null))
            return InferredColumnResult(
                schema=ColumnSchema(
                    column_id=generate_id("col", 12),
                    ordinal_position=ordinal_position,
                    original_name=raw_name,
                    column_name=sanitized_name,
                    logical_type="mixed",
                    physical_type="VARCHAR",
                    classification="categorical",
                    nullable=nullable,
                    missing_count=missing_count,
                    missing_pct=missing_pct,
                    unique_count=unique_count,
                    sample_values=samples,
                    date_parsing_confidence=date_conf,
                    ambiguous_date_format=False,
                ),
                date_format=date_fmt,
                invalid_date_count=invalid_dates,
            )
        if ambiguous:
            return InferredColumnResult(
                schema=ColumnSchema(
                    column_id=generate_id("col", 12),
                    ordinal_position=ordinal_position,
                    original_name=raw_name,
                    column_name=sanitized_name,
                    logical_type="string",
                    physical_type="VARCHAR",
                    classification="categorical",
                    nullable=nullable,
                    missing_count=missing_count,
                    missing_pct=missing_pct,
                    unique_count=unique_count,
                    sample_values=samples,
                    date_parsing_confidence=date_conf,
                    ambiguous_date_format=True,
                ),
                inconsistent_format_count=len(non_null),
            )

    # Check case/whitespace inconsistency for string columns
    folded_unique = len({v.strip().lower() for v in non_null})
    inconsistent_case = max(0, unique_count - folded_unique) if unique_count <= 100 else 0

    uniqueness_ratio = unique_count / len(non_null)
    is_identifier = uniqueness_ratio >= 0.85 and (
        sanitized_name == "id" or sanitized_name.endswith(("_id", "_key", "_code"))
    )
    return InferredColumnResult(
        schema=ColumnSchema(
            column_id=generate_id("col", 12),
            ordinal_position=ordinal_position,
            original_name=raw_name,
            column_name=sanitized_name,
            logical_type="string",
            physical_type="VARCHAR",
            classification="identifier" if is_identifier else "categorical",
            nullable=nullable,
            missing_count=missing_count,
            missing_pct=missing_pct,
            unique_count=unique_count,
            sample_values=samples,
        ),
        inconsistent_format_count=inconsistent_case,
    )


def build_typed_dataframe(
    rows: list[list[str]],
    inferred_columns: list[InferredColumnResult],
) -> pd.DataFrame:
    """Construct a typed Pandas DataFrame using inferred schemas without losing leading zeros."""
    col_data: dict[str, Any] = {}

    for idx, col_info in enumerate(inferred_columns):
        schema = col_info.schema
        normalized_vals = [
            None if (v := rows[r][idx].strip()) in NULL_TOKENS else v for r in range(len(rows))
        ]

        if schema.logical_type == "integer":
            col_data[schema.column_name] = pd.Series(
                [int(v) if v is not None else pd.NA for v in normalized_vals],
                dtype="Int64",
            )
        elif schema.logical_type == "float":
            col_data[schema.column_name] = pd.Series(
                [float(v) if v is not None else float("nan") for v in normalized_vals],
                dtype="float64",
            )
        elif schema.logical_type == "boolean":
            true_vals = {"true", "yes", "1"}
            col_data[schema.column_name] = pd.Series(
                [None if v is None else (v.lower() in true_vals) for v in normalized_vals],
                dtype="boolean",
            )
        elif schema.logical_type == "date":
            fmt = col_info.date_format or "%Y-%m-%d"
            parsed = [
                datetime.strptime(v.replace("/", "-") if fmt == "%Y-%m-%d" else v, fmt).date()
                if v is not None
                else None
                for v in normalized_vals
            ]
            col_data[schema.column_name] = pd.Series(parsed, dtype="object")
        elif schema.logical_type == "datetime":
            col_data[schema.column_name] = pd.to_datetime(
                pd.Series(normalized_vals, dtype="object"),
                errors="coerce",
            )
        else:
            col_data[schema.column_name] = pd.Series(normalized_vals, dtype="object")

    return pd.DataFrame(col_data)
