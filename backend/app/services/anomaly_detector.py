"""Explainable statistical anomaly detection using IQR, MAD, and Isolation Forest."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.impute import SimpleImputer
from sklearn.preprocessing import StandardScaler

from app.core.exceptions import AppError
from app.repositories.dataset_repo import DatasetRepository
from app.schemas.anomaly import (
    AnomalyDetectRequest,
    AnomalyDetectResponse,
    AnomalyFinding,
    AnomalyMethodSummary,
    AnomalySeverity,
    UniqueAnomalousRecord,
)
from app.schemas.chart import PlotlyChartSpec
from app.schemas.dataset import ColumnSchema
from app.services.chart_builder import build_chart_spec
from app.services.csv_ingestion import CsvIngestionService
from app.services.profiler import json_safe

MIN_ROWS_FOR_DETECTION = 5
ISOLATION_FOREST_SEED = 42


def _is_identifier_column(col: ColumnSchema) -> bool:
    name = col.column_name.lower()
    return (
        col.classification == "identifier"
        or name == "id"
        or name.endswith(("_id", "_key", "_code", "postal_code", "zip", "zip_code"))
    )


def _pick_record_identifier(df: pd.DataFrame, columns: list[ColumnSchema]) -> str | None:
    for col in columns:
        if _is_identifier_column(col) and col.column_name in df.columns:
            return col.column_name
    return None


def _row_context(df: pd.DataFrame, idx: int, columns: list[ColumnSchema]) -> dict[str, Any]:
    ctx: dict[str, Any] = {}
    for col in columns[:6]:
        if col.column_name in df.columns:
            ctx[col.column_name] = json_safe(df.at[idx, col.column_name])
    return ctx


class AnomalyDetector:
    """Deterministic statistical and multivariate anomaly detector with quantitative explanations."""

    def __init__(
        self,
        dataset_repo: DatasetRepository,
        ingestion_service: CsvIngestionService,
    ) -> None:
        self._dataset_repo = dataset_repo
        self._ingestion = ingestion_service

    def detect(self, session_id: str, req: AnomalyDetectRequest) -> AnomalyDetectResponse:
        record = self._dataset_repo.get(session_id, req.dataset_id)
        if record is None:
            raise AppError(
                status_code=404,
                code="DATASET_NOT_FOUND",
                message=f"Dataset '{req.dataset_id}' was not found in this session.",
            )

        columns = self._dataset_repo.get_columns(session_id, record.id)
        df = self._ingestion.load_typed_dataframe(record)
        total_rows = int(len(df))
        id_col = _pick_record_identifier(df, columns)

        if total_rows < MIN_ROWS_FOR_DETECTION:
            return AnomalyDetectResponse(
                dataset_id=record.id,
                table_name=record.table_name,
                total_rows_scanned=total_rows,
                anomaly_count=0,
                warnings=[
                    f"Dataset has {total_rows} row(s); at least {MIN_ROWS_FOR_DETECTION} rows are "
                    "required for reliable statistical anomaly detection."
                ],
            )

        col_by_name = {c.column_name: c for c in columns}
        explicit_request = req.columns is not None
        candidate_names = req.columns if req.columns is not None else [c.column_name for c in columns]

        numeric_cols: list[str] = []
        skipped: dict[str, str] = {}
        for name in candidate_names:
            meta = col_by_name.get(name)
            if meta is None:
                skipped[name] = "Column does not exist in dataset."
                continue
            if meta.logical_type not in ("integer", "float"):
                skipped[name] = f"Non-numeric column ({meta.logical_type})."
                continue
            if not explicit_request and _is_identifier_column(meta):
                skipped[name] = "Identifier column excluded by default."
                continue
            series = pd.to_numeric(df[name], errors="coerce").replace([np.inf, -np.inf], np.nan).dropna()
            if len(series) < MIN_ROWS_FOR_DETECTION:
                skipped[name] = (
                    f"Insufficient non-null numeric observations ({len(series)} < {MIN_ROWS_FOR_DETECTION})."
                )
                continue
            if series.nunique() <= 1:
                skipped[name] = "Constant column (zero variance)."
                continue
            numeric_cols.append(name)

        if not numeric_cols:
            return AnomalyDetectResponse(
                dataset_id=record.id,
                table_name=record.table_name,
                total_rows_scanned=total_rows,
                anomaly_count=0,
                warnings=["No eligible variable numeric columns were available for anomaly detection."],
            )

        run_iqr = req.method in ("auto", "iqr")
        run_mad = req.method in ("auto", "mad")
        run_iforest = req.method == "isolation_forest" or (
            req.method == "auto" and len(numeric_cols) >= 2 and total_rows >= 10
        )

        findings: list[AnomalyFinding] = []
        summaries: list[AnomalyMethodSummary] = []
        warnings: list[str] = []

        if run_iqr:
            iqr_findings, iqr_summary = self._run_iqr(
                df=df,
                dataset_id=record.id,
                table_name=record.table_name,
                columns=columns,
                numeric_cols=numeric_cols,
                skipped=skipped,
                id_col=id_col,
                multiplier=req.iqr_multiplier,
            )
            findings.extend(iqr_findings)
            summaries.append(iqr_summary)

        if run_mad:
            mad_findings, mad_summary = self._run_mad(
                df=df,
                dataset_id=record.id,
                table_name=record.table_name,
                columns=columns,
                numeric_cols=numeric_cols,
                skipped=skipped,
                id_col=id_col,
                threshold=req.mad_threshold,
            )
            findings.extend(mad_findings)
            summaries.append(mad_summary)

        if run_iforest:
            if len(numeric_cols) < 2 and req.method == "isolation_forest":
                warnings.append(
                    "Isolation Forest works best with >=2 numeric features; ran on available feature(s)."
                )
            if_findings, if_summary = self._run_isolation_forest(
                df=df,
                dataset_id=record.id,
                table_name=record.table_name,
                columns=columns,
                numeric_cols=numeric_cols,
                skipped=skipped,
                id_col=id_col,
                contamination=req.contamination,
            )
            findings.extend(if_findings)
            summaries.append(if_summary)

        # Deduplicate repeated (row_index, column_name, method) flags across univariate methods
        deduped: list[AnomalyFinding] = []
        seen_keys: set[tuple[int, str, str]] = set()
        for item in findings:
            key = (item.row_index, item.column_name, item.method)
            if key not in seen_keys:
                seen_keys.add(key)
                deduped.append(item)

        severity_rank = {"high": 0, "medium": 1, "low": 2}
        deduped.sort(key=lambda f: (severity_rank[f.severity], -(abs(f.score or 0.0)), f.row_index))

        # Aggregate counts & deduplicate strictly by stable (dataset_id, row_index)
        findings_by_method: dict[str, int] = {}
        findings_by_column: dict[str, int] = {}
        row_buckets: dict[tuple[str, int], dict[str, Any]] = {}
        for item in deduped:
            findings_by_method[item.method] = findings_by_method.get(item.method, 0) + 1
            findings_by_column[item.column_name] = findings_by_column.get(item.column_name, 0) + 1
            rkey = (item.dataset_id, item.row_index)
            bucket = row_buckets.get(rkey)
            if bucket is None:
                row_buckets[rkey] = {
                    "dataset_id": item.dataset_id,
                    "table_name": item.table_name,
                    "row_index": item.row_index,
                    "record_id": item.record_id,
                    "methods": [item.method],
                    "columns": [item.column_name],
                    "observed": {item.column_name: item.observed_value},
                    "highest_severity": item.severity,
                    "reasons": [item.explanation],
                    "context": item.row_context,
                }
            else:
                if item.method not in bucket["methods"]:
                    bucket["methods"].append(item.method)
                if item.column_name not in bucket["columns"]:
                    bucket["columns"].append(item.column_name)
                bucket["observed"].setdefault(item.column_name, item.observed_value)
                if severity_rank[item.severity] < severity_rank[bucket["highest_severity"]]:
                    bucket["highest_severity"] = item.severity
                if item.explanation not in bucket["reasons"]:
                    bucket["reasons"].append(item.explanation)

        unique_records: list[UniqueAnomalousRecord] = [
            UniqueAnomalousRecord(
                dataset_id=b["dataset_id"],
                table_name=b["table_name"],
                row_index=b["row_index"],
                record_id=b["record_id"],
                methods_flagged=list(b["methods"]),  # type: ignore[arg-type]
                columns_flagged=list(b["columns"]),
                observed_values=dict(b["observed"]),
                highest_severity=b["highest_severity"],
                combined_reasons=list(b["reasons"]),
                row_context=dict(b["context"]),
            )
            for b in sorted(
                row_buckets.values(),
                key=lambda x: (
                    severity_rank[x["highest_severity"]],
                    -len(x["methods"]),
                    x["row_index"],
                ),
            )
        ]

        charts: list[PlotlyChartSpec] = []
        if numeric_cols:
            target_col = numeric_cols[0]
            # Prefer a column that actually produced findings for visual clarity
            for f in deduped:
                if f.column_name in numeric_cols:
                    target_col = f.column_name
                    break
            chart_rows = [
                {target_col: json_safe(v)}
                for v in pd.to_numeric(df[target_col], errors="coerce").dropna().tolist()[:500]
            ]
            if chart_rows:
                charts.append(
                    build_chart_spec(
                        chart_type="box",
                        columns=[target_col],
                        rows=chart_rows,
                        title=f"Distribution & Outliers: {target_col}",
                        y_column=target_col,
                    )
                )

        return AnomalyDetectResponse(
            dataset_id=record.id,
            table_name=record.table_name,
            total_rows_scanned=total_rows,
            anomaly_count=len(deduped),
            total_findings_count=len(deduped),
            unique_anomalous_records_count=len(unique_records),
            findings_by_method=findings_by_method,
            findings_by_column=findings_by_column,
            unique_records=unique_records[:100],
            method_summaries=summaries,
            findings=deduped[:100],
            charts=charts,
            warnings=warnings,
        )

    def _run_iqr(
        self,
        *,
        df: pd.DataFrame,
        dataset_id: str,
        table_name: str,
        columns: list[ColumnSchema],
        numeric_cols: list[str],
        skipped: dict[str, str],
        id_col: str | None,
        multiplier: float,
    ) -> tuple[list[AnomalyFinding], AnomalyMethodSummary]:
        findings: list[AnomalyFinding] = []
        evaluated: list[str] = []
        col_fences: dict[str, dict[str, float]] = {}

        for col in numeric_cols:
            series = pd.to_numeric(df[col], errors="coerce").replace([np.inf, -np.inf], np.nan)
            valid = series.dropna()
            q1, q3 = np.percentile(valid.to_numpy(dtype=float), [25, 75])
            iqr = float(q3 - q1)
            if iqr <= 0.0:
                continue
            lower = float(q1 - multiplier * iqr)
            upper = float(q3 + multiplier * iqr)
            evaluated.append(col)
            col_fences[col] = {
                "q1": round(float(q1), 4),
                "q3": round(float(q3), 4),
                "iqr": round(iqr, 4),
                "lower_fence": round(lower, 4),
                "upper_fence": round(upper, 4),
            }

            mask = valid[(valid < lower) | (valid > upper)]
            for idx, obs in mask.items():
                val = float(obs)
                dist = (lower - val) / iqr if val < lower else (val - upper) / iqr
                severity: AnomalySeverity = "high" if dist >= 3.0 else ("medium" if dist >= 1.5 else "low")
                rec_id = str(df.at[idx, id_col]) if id_col else None
                direction = "below lower fence" if val < lower else "above upper fence"
                findings.append(
                    AnomalyFinding(
                        dataset_id=dataset_id,
                        table_name=table_name,
                        row_index=int(idx),
                        record_id=rec_id,
                        column_name=col,
                        feature_set=[col],
                        observed_value=json_safe(val),
                        expected_range=f"[{lower:,.2f}, {upper:,.2f}]",
                        method="iqr",
                        threshold=f"IQR multiplier={multiplier} (Q1={q1:,.2f}, Q3={q3:,.2f}, IQR={iqr:,.2f})",
                        score=round(dist, 4),
                        severity=severity,
                        explanation=(
                            f"Value {val:,.2f} in '{col}' lies {dist:.2f}x IQR {direction} "
                            f"(expected [{lower:,.2f}, {upper:,.2f}]). "
                            "Statistical outlier; not necessarily an error."
                        ),
                        row_context=_row_context(df, int(idx), columns),
                    )
                )

        summary = AnomalyMethodSummary(
            method="iqr",
            parameters={"iqr_multiplier": multiplier, "fences": col_fences},
            columns_evaluated=evaluated,
            skipped_columns=skipped,
            notes=["Interquartile Range (Q1 - k*IQR, Q3 + k*IQR) applied per numeric non-identifier column."],
        )
        return findings, summary

    def _run_mad(
        self,
        *,
        df: pd.DataFrame,
        dataset_id: str,
        table_name: str,
        columns: list[ColumnSchema],
        numeric_cols: list[str],
        skipped: dict[str, str],
        id_col: str | None,
        threshold: float,
    ) -> tuple[list[AnomalyFinding], AnomalyMethodSummary]:
        findings: list[AnomalyFinding] = []
        evaluated: list[str] = []
        notes: list[str] = []

        for col in numeric_cols:
            series = pd.to_numeric(df[col], errors="coerce").replace([np.inf, -np.inf], np.nan)
            valid = series.dropna()
            arr = valid.to_numpy(dtype=float)
            median = float(np.median(arr))
            mad = float(np.median(np.abs(arr - median)))
            if mad == 0.0:
                notes.append(f"Skipped MAD on '{col}' because Median Absolute Deviation is 0.")
                continue
            evaluated.append(col)
            scale = mad / 0.6745
            lower = median - threshold * scale
            upper = median + threshold * scale
            mod_z = 0.6745 * (valid - median) / mad
            outliers = mod_z[mod_z.abs() > threshold]
            for idx, zval in outliers.items():
                val = float(valid.loc[idx])
                abs_z = abs(float(zval))
                severity: AnomalySeverity = (
                    "high" if abs_z >= threshold * 2.0 else ("medium" if abs_z >= threshold * 1.3 else "low")
                )
                rec_id = str(df.at[idx, id_col]) if id_col else None
                findings.append(
                    AnomalyFinding(
                        dataset_id=dataset_id,
                        table_name=table_name,
                        row_index=int(idx),
                        record_id=rec_id,
                        column_name=col,
                        feature_set=[col],
                        observed_value=json_safe(val),
                        expected_range=f"[{lower:,.2f}, {upper:,.2f}]",
                        method="mad",
                        threshold=f"|Modified Z| > {threshold} (median={median:,.2f}, MAD={mad:,.2f})",
                        score=round(abs_z, 4),
                        severity=severity,
                        explanation=(
                            f"Value {val:,.2f} in '{col}' has Modified Z-Score {abs_z:.2f} "
                            f"(threshold {threshold}, median {median:,.2f})."
                        ),
                        row_context=_row_context(df, int(idx), columns),
                    )
                )

        summary = AnomalyMethodSummary(
            method="mad",
            parameters={"mad_threshold": threshold},
            columns_evaluated=evaluated,
            skipped_columns=skipped,
            notes=notes or ["Robust Modified Z-Score (0.6745 * |x - median| / MAD) applied."],
        )
        return findings, summary

    def _run_isolation_forest(
        self,
        *,
        df: pd.DataFrame,
        dataset_id: str,
        table_name: str,
        columns: list[ColumnSchema],
        numeric_cols: list[str],
        skipped: dict[str, str],
        id_col: str | None,
        contamination: float,
    ) -> tuple[list[AnomalyFinding], AnomalyMethodSummary]:
        feature_df = df[numeric_cols].apply(pd.to_numeric, errors="coerce").replace([np.inf, -np.inf], np.nan)
        imputer = SimpleImputer(strategy="median")
        scaler = StandardScaler()
        x_imputed = imputer.fit_transform(feature_df)
        x_scaled = scaler.fit_transform(x_imputed)

        model = IsolationForest(
            contamination=contamination,
            random_state=ISOLATION_FOREST_SEED,
        )
        preds = model.fit_predict(x_scaled)
        # Negate decision_function so higher score = stronger relative isolation
        raw_scores = -model.decision_function(x_scaled)

        findings: list[AnomalyFinding] = []
        col_medians = {
            col: float(np.nanmedian(feature_df[col].to_numpy(dtype=float))) for col in numeric_cols
        }
        col_stds = {
            col: max(1e-9, float(np.nanstd(feature_df[col].to_numpy(dtype=float)))) for col in numeric_cols
        }

        for pos, pred in enumerate(preds):
            if pred != -1:
                continue
            row_idx = int(df.index[pos])
            # Identify strongest contributing feature via standardized distance from median
            top_feat = max(
                numeric_cols,
                key=lambda c: abs(
                    (float(x_imputed[pos, numeric_cols.index(c)]) - col_medians[c]) / col_stds[c]
                ),
            )
            score_val = round(float(raw_scores[pos]), 4)
            severity: AnomalySeverity = (
                "high" if score_val >= 0.12 else ("medium" if score_val >= 0.04 else "low")
            )
            rec_id = str(df.at[row_idx, id_col]) if id_col else None
            obs_val = json_safe(df.at[row_idx, top_feat])

            findings.append(
                AnomalyFinding(
                    dataset_id=dataset_id,
                    table_name=table_name,
                    row_index=row_idx,
                    record_id=rec_id,
                    column_name=top_feat,
                    feature_set=list(numeric_cols),
                    observed_value=obs_val,
                    expected_range="Multivariate inlier region",
                    method="isolation_forest",
                    threshold=f"contamination={contamination}, random_state={ISOLATION_FOREST_SEED}",
                    score=score_val,
                    severity=severity,
                    explanation=(
                        f"Multivariate Isolation Forest isolated row {row_idx}"
                        + (f" ({rec_id})" if rec_id else "")
                        + f" across {len(numeric_cols)} numeric features; "
                        f"primary driver '{top_feat}'={obs_val} "
                        f"(relative isolation score={score_val}; not a calibrated probability)."
                    ),
                    row_context=_row_context(df, row_idx, columns),
                )
            )

        summary = AnomalyMethodSummary(
            method="isolation_forest",
            parameters={
                "contamination": contamination,
                "random_state": ISOLATION_FOREST_SEED,
                "preprocessing": "SimpleImputer(median) + StandardScaler",
            },
            columns_evaluated=numeric_cols,
            skipped_columns=skipped,
            notes=[
                "Multivariate Isolation Forest scores reflect relative isolation depth, "
                "not calibrated probabilities."
            ],
        )
        return findings, summary
