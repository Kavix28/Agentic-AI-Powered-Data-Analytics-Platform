"""Tests for explainable statistical anomaly detection (IQR, MAD, Isolation Forest)."""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path

from app.core.config import Settings
from app.core.ids import generate_session_id, utc_after_hours_iso, utc_now_iso
from app.repositories.dataset_repo import DatasetRepository
from app.repositories.session_repo import SessionRepository
from app.repositories.sqlite_db import SQLiteDatabase
from app.schemas.anomaly import AnomalyDetectRequest
from app.services.anomaly_detector import AnomalyDetector
from app.services.csv_ingestion import CsvIngestionService
from app.services.file_store import FileStore

SAMPLE_DIR = Path(__file__).resolve().parents[2] / "sample_data"


def _make_detector(tmp_path: Path):
    settings = Settings(database_path=tmp_path / "anom.db", upload_dir=tmp_path / "uploads")
    db = SQLiteDatabase(settings.database_path)
    db.initialize()
    file_store = FileStore(settings.upload_dir)
    session_repo = SessionRepository(db)
    dataset_repo = DatasetRepository(db)
    ingestion = CsvIngestionService(dataset_repo, file_store, settings)
    detector = AnomalyDetector(dataset_repo, ingestion)
    sid = generate_session_id()
    session_repo.create(
        session_id=sid,
        created_at=utc_now_iso(),
        expires_at=utc_after_hours_iso(24),
    )
    return db, settings, ingestion, detector, sid


def _ingest_local_csv(ingestion: CsvIngestionService, sid: str, filename: str, content: bytes):
    from io import BytesIO

    from fastapi import UploadFile

    upload = UploadFile(filename=filename, file=BytesIO(content))
    ds = asyncio.run(ingestion.ingest_upload(sid, upload))
    return ds.dataset_id


def test_sample_sales_injected_anomalies_ord1157_ord1158_detected(tmp_path: Path) -> None:
    db, _, ingestion, detector, sid = _make_detector(tmp_path)
    try:
        sales_bytes = (SAMPLE_DIR / "sales.csv").read_bytes()
        ds_id = _ingest_local_csv(ingestion, sid, "sales.csv", sales_bytes)

        out = detector.detect(sid, AnomalyDetectRequest(dataset_id=ds_id, method="auto"))
        assert out.total_rows_scanned == 158
        assert out.anomaly_count > 0

        methods_used = {s.method for s in out.method_summaries}
        assert {"iqr", "mad", "isolation_forest"}.issubset(methods_used)

        by_record = {}
        for f in out.findings:
            if f.record_id:
                by_record.setdefault(f.record_id, []).append(f)

        # EX-06 ground truth: ORD-1157 (revenue=54720.0, qty=120) and ORD-1158 (profit=-2235.0)
        assert "ORD-1157" in by_record
        assert "ORD-1158" in by_record
        assert any(
            f.column_name == "revenue" and float(f.observed_value) == 54720.0 for f in by_record["ORD-1157"]
        )
        assert any(
            f.column_name == "profit" and float(f.observed_value) == -2235.0 for f in by_record["ORD-1158"]
        )

        # Identifier columns must be excluded automatically
        for summary in out.method_summaries:
            assert "order_id" in summary.skipped_columns
            assert "order_id" not in summary.columns_evaluated
            if summary.method == "isolation_forest":
                assert any("not calibrated probabilities" in n.lower() for n in summary.notes)
    finally:
        db.close()


def test_iqr_mad_isolation_reproducibility_and_edge_cases(tmp_path: Path) -> None:
    db, _, ingestion, detector, sid = _make_detector(tmp_path)
    try:
        # Dataset with constant col, zero-MAD col, missing/NaN, insufficient col, and clear IQR/MAD outlier
        csv_data = (
            b"rec_id,constant_col,zero_mad_col,metric_a,metric_b\n"
            b"R1,5,10,100,10\n"
            b"R2,5,10,102,11\n"
            b"R3,5,10,98,9\n"
            b"R4,5,10,101,10\n"
            b"R5,5,10,99,12\n"
            b"R6,5,10,103,11\n"
            b"R7,5,10,100,10\n"
            b"R8,5,10,97,9\n"
            b"R9,5,10,104,13\n"
            b"R10,5,10,99,10\n"
            b"R11,5,10,102,11\n"
            b"R12,5,999,5000,800\n"
        )
        ds_id = _ingest_local_csv(ingestion, sid, "synthetic.csv", csv_data)

        iqr_res = detector.detect(
            sid, AnomalyDetectRequest(dataset_id=ds_id, method="iqr", iqr_multiplier=1.5)
        )
        assert any(f.record_id == "R12" and f.column_name == "metric_a" for f in iqr_res.findings)
        iqr_summary = iqr_res.method_summaries[0]
        assert "constant_col" in iqr_summary.skipped_columns
        assert "fences" in iqr_summary.parameters

        mad_res = detector.detect(
            sid, AnomalyDetectRequest(dataset_id=ds_id, method="mad", mad_threshold=3.5)
        )
        assert any(f.record_id == "R12" and f.column_name == "metric_a" for f in mad_res.findings)
        assert any("zero_mad_col" in note for note in mad_res.method_summaries[0].notes)

        # Isolation Forest deterministic reproducibility
        if1 = detector.detect(sid, AnomalyDetectRequest(dataset_id=ds_id, method="isolation_forest"))
        if2 = detector.detect(sid, AnomalyDetectRequest(dataset_id=ds_id, method="isolation_forest"))
        assert [(f.row_index, f.score) for f in if1.findings] == [
            (f.row_index, f.score) for f in if2.findings
        ]

        # Insufficient rows (<5) yields graceful warning rather than crashing
        tiny_csv = b"rec_id,val\nA,1\nB,2\nC,100\n"
        tiny_id = _ingest_local_csv(ingestion, sid, "tiny.csv", tiny_csv)
        tiny_res = detector.detect(sid, AnomalyDetectRequest(dataset_id=tiny_id, method="auto"))
        assert tiny_res.anomaly_count == 0
        assert tiny_res.warnings

        # Explicit identifier column selection still allows targeted check if requested
        explicit_res = detector.detect(
            sid, AnomalyDetectRequest(dataset_id=ds_id, columns=["metric_a"], method="iqr")
        )
        assert all(f.column_name == "metric_a" for f in explicit_res.findings)
    finally:
        shutil.rmtree(tmp_path / "uploads", ignore_errors=True)
        db.close()
