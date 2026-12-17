"""Dataset descriptive statistics profiler and deterministic data quality analyzer."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import numpy as np
import pandas as pd

from app.schemas.dataset import (
    CategoricalColumnStats,
    CategoryFrequency,
    ColumnProfileDetail,
    DataQualityFinding,
    DataQualityReport,
    DataQualityScoreBreakdown,
    DatasetProfileResponse,
    NumericColumnStats,
    TemporalColumnStats,
)
from app.services.schema_inference import InferredColumnResult


def json_safe(value: Any) -> Any:
    """Convert NumPy/Pandas scalars, NaN/Inf, and dates into valid JSON primitives."""
    if value is None or value is pd.NA or value is pd.NaT:
        return None
    if isinstance(value, (np.bool_, bool)):
        return bool(value)
    if isinstance(value, (np.integer, int)):
        return int(value)
    if isinstance(value, Decimal):
        fval = float(value)
        return round(fval, 6) if math.isfinite(fval) else None
    if isinstance(value, (np.floating, float)):
        fval = float(value)
        return round(fval, 6) if math.isfinite(fval) else None
    if isinstance(value, (pd.Timestamp, datetime, date)):
        return value.isoformat()
    if pd.isna(value):
        return None
    return value


@dataclass(frozen=True, slots=True)
class ProfilingOutput:
    """Combined dataset profile, quality report, and suggested starter questions."""

    profile: DatasetProfileResponse
    quality_report: DataQualityReport
    missing_value_count: int
    duplicate_row_count: int
    suggested_questions: list[str]


def _compute_numeric_stats(series: pd.Series, missing_pct: float) -> NumericColumnStats:
    numeric = pd.to_numeric(series, errors="coerce").dropna()
    if numeric.empty:
        return NumericColumnStats(count=0, missing_pct=missing_pct)
    q25, q50, q75 = np.percentile(numeric.to_numpy(dtype=float), [25, 50, 75])
    std_val = float(numeric.std(ddof=1)) if len(numeric) > 1 else 0.0
    return NumericColumnStats(
        count=int(len(numeric)),
        min=json_safe(numeric.min()),
        max=json_safe(numeric.max()),
        mean=json_safe(numeric.mean()),
        median=json_safe(numeric.median()),
        std=json_safe(std_val),
        sum=json_safe(numeric.sum()),
        q25=json_safe(q25),
        q50=json_safe(q50),
        q75=json_safe(q75),
        missing_pct=missing_pct,
    )


def _compute_categorical_stats(
    series: pd.Series,
    missing_pct: float,
    unique_count: int,
) -> CategoricalColumnStats:
    non_null = series.dropna().astype(str)
    non_null_total = len(non_null)
    cardinality_ratio = round(unique_count / non_null_total, 4) if non_null_total else 0.0
    top_counts = non_null.value_counts().head(10)
    top_categories = [
        CategoryFrequency(
            value=str(idx)[:80],
            count=int(cnt),
            pct=round((int(cnt) / non_null_total) * 100.0, 2) if non_null_total else 0.0,
        )
        for idx, cnt in top_counts.items()
    ]
    return CategoricalColumnStats(
        unique_count=unique_count,
        cardinality_ratio=cardinality_ratio,
        top_categories=top_categories,
        missing_pct=missing_pct,
    )


def _compute_temporal_stats(
    series: pd.Series,
    missing_pct: float,
    invalid_count: int,
) -> tuple[TemporalColumnStats, int]:
    parsed = pd.to_datetime(series, errors="coerce").dropna()
    if parsed.empty:
        return TemporalColumnStats(invalid_count=invalid_count, missing_pct=missing_pct), 0

    current_year = datetime.now().year
    suspicious = int(((parsed.dt.year < 1900) | (parsed.dt.year > current_year + 5)).sum())
    return (
        TemporalColumnStats(
            earliest=parsed.min().date().isoformat(),
            latest=parsed.max().date().isoformat(),
            invalid_count=invalid_count,
            missing_pct=missing_pct,
        ),
        suspicious,
    )


def _build_suggested_questions(inferred_results: list[InferredColumnResult]) -> list[str]:
    schemas = [r.schema for r in inferred_results]
    numeric_cols = [s.column_name for s in schemas if s.classification == "numeric"]
    cat_cols = [s.column_name for s in schemas if s.classification == "categorical"]
    date_cols = [s.column_name for s in schemas if s.classification == "temporal"]

    suggestions: list[str] = []
    if cat_cols and numeric_cols:
        suggestions.append(f"Which {cat_cols[0]} generated the highest {numeric_cols[0]}?")
    if date_cols and numeric_cols:
        suggestions.append(f"Show monthly {numeric_cols[0]} trends over {date_cols[0]}.")
    if numeric_cols:
        suggestions.append(f"Detect statistical anomalies in {numeric_cols[0]}.")
    if len(cat_cols) >= 2 and numeric_cols:
        suggestions.append(f"Compare {numeric_cols[0]} across {cat_cols[1]}.")
    if not suggestions:
        suggestions.append("Summarize the key distributions and missing values in this dataset.")
    return suggestions[:4]


def profile_dataset(
    *,
    dataset_id: str,
    table_name: str,
    df: pd.DataFrame,
    inferred_results: list[InferredColumnResult],
    normalization_notes: list[str],
) -> ProfilingOutput:
    """Compute bounded descriptive statistics and deterministic data quality checks."""
    row_count = int(len(df))
    column_count = int(len(inferred_results))
    duplicate_row_count = int(df.duplicated().sum()) if row_count else 0
    missing_cell_count = int(df.isna().sum().sum()) if row_count and column_count else 0

    column_profiles: list[ColumnProfileDetail] = []
    findings: list[DataQualityFinding] = []

    empty_col_count = 0
    mixed_col_count = 0
    ambiguous_date_cols = 0
    suspicious_date_cols = 0

    if duplicate_row_count > 0:
        dup_pct = round((duplicate_row_count / row_count) * 100.0, 2)
        findings.append(
            DataQualityFinding(
                check_id="DQ_DUPLICATE_ROWS",
                severity="warning",
                dataset_id=dataset_id,
                table_name=table_name,
                column_name=None,
                affected_rows=duplicate_row_count,
                affected_pct=dup_pct,
                explanation=f"Detected {duplicate_row_count} exact duplicate row(s) ({dup_pct}%).",
                remediation=(
                    "Verify whether repeated rows represent legitimate transactions or duplicate imports."
                ),
            )
        )

    for info in inferred_results:
        col = info.schema
        series = df[col.column_name]
        non_null_count = max(0, row_count - col.missing_count)

        num_stats = None
        cat_stats = None
        temp_stats = None

        if col.logical_type in ("integer", "float"):
            num_stats = _compute_numeric_stats(series, col.missing_pct)
            num_vals = pd.to_numeric(series, errors="coerce").replace([np.inf, -np.inf], np.nan).dropna()
            cname = col.column_name.lower()
            non_neg_domain = any(
                tok in cname for tok in ("quantity", "qty", "unit_price", "unit_cost", "price", "age")
            )
            if non_neg_domain and len(num_vals) > 0:
                neg_count = int((num_vals < 0).sum())
                if neg_count > 0:
                    findings.append(
                        DataQualityFinding(
                            check_id="DQ_SUSPICIOUS_NUMERIC_RANGE",
                            severity="info",
                            dataset_id=dataset_id,
                            table_name=table_name,
                            column_name=col.column_name,
                            affected_rows=neg_count,
                            affected_pct=round((neg_count / row_count) * 100.0, 2) if row_count else 0.0,
                            explanation=(
                                f"Column '{col.original_name}' has {neg_count} negative value(s) in "
                                "a typically non-negative measure; informational, not assumed invalid."
                            ),
                            remediation="Verify whether negative values reflect credits or entry errors.",
                        )
                    )
        elif col.logical_type in ("date", "datetime"):
            temp_stats, suspicious_dates = _compute_temporal_stats(
                series, col.missing_pct, info.invalid_date_count
            )
            if suspicious_dates > 0:
                suspicious_date_cols += 1
                findings.append(
                    DataQualityFinding(
                        check_id="DQ_SUSPICIOUS_DATES",
                        severity="warning",
                        dataset_id=dataset_id,
                        table_name=table_name,
                        column_name=col.column_name,
                        affected_rows=suspicious_dates,
                        affected_pct=(round((suspicious_dates / row_count) * 100.0, 2) if row_count else 0.0),
                        explanation=(
                            f"Column '{col.original_name}' has {suspicious_dates} date(s) "
                            "before 1900 or >5 years in the future."
                        ),
                        remediation="Inspect outlier timestamps for placeholder or typo dates.",
                    )
                )
        else:
            cat_stats = _compute_categorical_stats(series, col.missing_pct, col.unique_count)

        column_profiles.append(
            ColumnProfileDetail(
                column_name=col.column_name,
                original_name=col.original_name,
                logical_type=col.logical_type,
                classification=col.classification,
                numeric_stats=num_stats,
                categorical_stats=cat_stats,
                temporal_stats=temp_stats,
            )
        )

        # Quality checks
        if col.missing_count == row_count and row_count > 0:
            empty_col_count += 1
            findings.append(
                DataQualityFinding(
                    check_id="DQ_EMPTY_COLUMN",
                    severity="warning",
                    dataset_id=dataset_id,
                    table_name=table_name,
                    column_name=col.column_name,
                    affected_rows=row_count,
                    affected_pct=100.0,
                    explanation=f"Column '{col.original_name}' contains only missing values.",
                    remediation="Exclude this column from metric aggregations or verify source export.",
                )
            )
        elif col.missing_count > 0:
            findings.append(
                DataQualityFinding(
                    check_id="DQ_MISSING_VALUES",
                    severity="critical" if col.missing_pct >= 50.0 else "warning",
                    dataset_id=dataset_id,
                    table_name=table_name,
                    column_name=col.column_name,
                    affected_rows=col.missing_count,
                    affected_pct=col.missing_pct,
                    explanation=(
                        f"Column '{col.original_name}' is missing {col.missing_count} value(s) "
                        f"({col.missing_pct}%)."
                    ),
                    remediation="Filter nulls explicitly or apply domain-appropriate imputation in queries.",
                )
            )

        if non_null_count > 1 and col.unique_count == 1:
            findings.append(
                DataQualityFinding(
                    check_id="DQ_CONSTANT_COLUMN",
                    severity="info",
                    dataset_id=dataset_id,
                    table_name=table_name,
                    column_name=col.column_name,
                    affected_rows=non_null_count,
                    affected_pct=round((non_null_count / row_count) * 100.0, 2) if row_count else 0.0,
                    explanation=f"Column '{col.original_name}' has a single constant non-null value.",
                    remediation="Informational: constant columns add no variance for segmentation.",
                )
            )

        if (
            col.classification == "categorical"
            and col.logical_type == "string"
            and row_count >= 20
            and non_null_count > 0
            and (col.unique_count / non_null_count) > 0.9
            and not col.ambiguous_date_format
        ):
            findings.append(
                DataQualityFinding(
                    check_id="DQ_HIGH_CARDINALITY",
                    severity="info",
                    dataset_id=dataset_id,
                    table_name=table_name,
                    column_name=col.column_name,
                    affected_rows=col.unique_count,
                    affected_pct=round((col.unique_count / non_null_count) * 100.0, 2),
                    explanation=(
                        f"Column '{col.original_name}' has high categorical cardinality "
                        f"({col.unique_count} distinct values across {non_null_count} rows)."
                    ),
                    remediation=(
                        "Verify whether this column is a free-text note or identifier rather than "
                        "a grouping dimension."
                    ),
                )
            )

        if col.logical_type == "mixed":
            mixed_col_count += 1
            bad_count = info.invalid_numeric_count or info.invalid_date_count
            if info.invalid_numeric_count > 0:
                findings.append(
                    DataQualityFinding(
                        check_id="DQ_INVALID_NUMERIC",
                        severity="warning",
                        dataset_id=dataset_id,
                        table_name=table_name,
                        column_name=col.column_name,
                        affected_rows=info.invalid_numeric_count,
                        affected_pct=(
                            round((info.invalid_numeric_count / row_count) * 100.0, 2) if row_count else 0.0
                        ),
                        explanation=(
                            f"Column '{col.original_name}' mixes numeric data with "
                            f"{info.invalid_numeric_count} non-numeric value(s) and was preserved as text."
                        ),
                        remediation=(
                            "Use TRY_CAST(...) in SQL or standardize non-numeric tokens before "
                            "numeric aggregation."
                        ),
                    )
                )
            else:
                findings.append(
                    DataQualityFinding(
                        check_id="DQ_MIXED_TYPES",
                        severity="warning",
                        dataset_id=dataset_id,
                        table_name=table_name,
                        column_name=col.column_name,
                        affected_rows=bad_count,
                        affected_pct=round((bad_count / row_count) * 100.0, 2) if row_count else 0.0,
                        explanation=f"Column '{col.original_name}' contains mixed value formats.",
                        remediation="Inspect heterogeneous values before casting.",
                    )
                )

        if col.ambiguous_date_format:
            ambiguous_date_cols += 1
            findings.append(
                DataQualityFinding(
                    check_id="DQ_INCONSISTENT_FORMATS",
                    severity="warning",
                    dataset_id=dataset_id,
                    table_name=table_name,
                    column_name=col.column_name,
                    affected_rows=non_null_count,
                    affected_pct=round((non_null_count / row_count) * 100.0, 2) if row_count else 0.0,
                    explanation=(
                        f"Column '{col.original_name}' contains ambiguous slash/dash dates "
                        "(all components <= 12); preserved as string rather than guessing DD/MM vs MM/DD."
                    ),
                    remediation=(
                        "Standardize dates to ISO-8601 (YYYY-MM-DD) or specify explicit STRPTIME format."
                    ),
                )
            )
        elif info.inconsistent_format_count > 0:
            findings.append(
                DataQualityFinding(
                    check_id="DQ_INCONSISTENT_FORMATS",
                    severity="info",
                    dataset_id=dataset_id,
                    table_name=table_name,
                    column_name=col.column_name,
                    affected_rows=info.inconsistent_format_count,
                    affected_pct=(
                        round((info.inconsistent_format_count / row_count) * 100.0, 2) if row_count else 0.0
                    ),
                    explanation=(
                        f"Column '{col.original_name}' has {info.inconsistent_format_count} "
                        "case/whitespace variant(s)."
                    ),
                    remediation="Consider LOWER(TRIM(...)) when grouping on this column.",
                )
            )

        if (
            (col.column_name == "id" or col.column_name.endswith("_id"))
            and non_null_count > 0
            and col.unique_count < non_null_count
        ):
            uniq_ratio = col.unique_count / non_null_count
            dup_id_rows = non_null_count - col.unique_count
            is_near_unique = uniq_ratio >= 0.85
            findings.append(
                DataQualityFinding(
                    check_id="DQ_IDENTIFIER_UNIQUENESS",
                    severity="warning" if is_near_unique else "info",
                    dataset_id=dataset_id,
                    table_name=table_name,
                    column_name=col.column_name,
                    affected_rows=dup_id_rows,
                    affected_pct=round((dup_id_rows / row_count) * 100.0, 2) if row_count else 0.0,
                    explanation=(
                        f"Identifier column '{col.original_name}' has {dup_id_rows} repeated value(s) "
                        f"({round(uniq_ratio * 100.0, 1)}% unique)."
                    ),
                    remediation=(
                        "Check for duplicate primary keys."
                        if is_near_unique
                        else (
                            "Informational: repeated IDs are normal for foreign-key columns "
                            "in transaction tables."
                        )
                    ),
                )
            )

    total_cells = max(1, row_count * max(1, column_count))
    missing_cell_pct = (missing_cell_count / total_cells) * 100.0
    duplicate_row_pct = (duplicate_row_count / max(1, row_count)) * 100.0

    penalties = {
        "missing_cells": round(min(35.0, missing_cell_pct * 0.7), 2),
        "duplicate_rows": round(min(20.0, duplicate_row_pct * 0.5), 2),
        "empty_columns": round(min(15.0, empty_col_count * 5.0), 2),
        "mixed_type_columns": round(min(15.0, mixed_col_count * 5.0), 2),
        "date_or_format_issues": round(min(15.0, (ambiguous_date_cols + suspicious_date_cols) * 3.0), 2),
    }
    quality_score = round(max(0.0, 100.0 - sum(penalties.values())), 2)
    breakdown = DataQualityScoreBreakdown(
        score=quality_score,
        formula=(
            "100 - min(35, missing_cell_pct*0.7) - min(20, duplicate_row_pct*0.5) "
            "- min(15, empty_cols*5) - min(15, mixed_cols*5) - min(15, date_format_issues*3)"
        ),
        penalties=penalties,
    )

    profile = DatasetProfileResponse(
        dataset_id=dataset_id,
        table_name=table_name,
        row_count=row_count,
        column_count=column_count,
        missing_value_count=missing_cell_count,
        duplicate_row_count=duplicate_row_count,
        quality_score=quality_score,
        column_profiles=column_profiles,
        normalization_notes=normalization_notes,
    )
    quality_report = DataQualityReport(
        dataset_id=dataset_id,
        table_name=table_name,
        quality_score=quality_score,
        breakdown=breakdown,
        missing_cell_count=missing_cell_count,
        duplicate_row_count=duplicate_row_count,
        findings=findings,
    )

    return ProfilingOutput(
        profile=profile,
        quality_report=quality_report,
        missing_value_count=missing_cell_count,
        duplicate_row_count=duplicate_row_count,
        suggested_questions=_build_suggested_questions(inferred_results),
    )
