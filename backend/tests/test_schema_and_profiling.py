"""Tests for schema inference, descriptive stats, data quality checks, and JSON safety."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

SAMPLE_DIR = Path(__file__).resolve().parents[2] / "sample_data"


def test_schema_inference_edge_cases_and_quality_checks(client: TestClient) -> None:
    sess = client.post("/api/v1/sessions").json()
    sid = sess["session_id"]
    hdrs = {"X-Session-ID": sid, "X-Session-Token": sess["access_token"]}
    quality_csv = (SAMPLE_DIR / "sales_with_quality_issues.csv").read_bytes()

    resp = client.post(
        f"/api/v1/sessions/{sid}/datasets",
        headers=hdrs,
        files=[("files", ("sales_with_quality_issues.csv", quality_csv, "text/csv"))],
    )
    assert resp.status_code == 201
    ds = resp.json()["uploaded"][0]
    ds_id = ds["dataset_id"]

    cols_by_name = {c["column_name"]: c for c in ds["columns"]}

    # Leading-zero postal codes preserved as string VARCHAR
    assert cols_by_name["postal_code"]["logical_type"] == "string"
    assert cols_by_name["postal_code"]["physical_type"] == "VARCHAR"
    assert "02139" in cols_by_name["postal_code"]["sample_values"]

    # Ambiguous slash dates preserved as string rather than silently misparsed
    assert cols_by_name["legacy_date"]["logical_type"] == "string"
    assert cols_by_name["legacy_date"]["ambiguous_date_format"] is True

    # Unambiguous ISO dates inferred cleanly
    assert cols_by_name["order_date"]["logical_type"] == "date"
    assert cols_by_name["order_date"]["physical_type"] == "DATE"

    # Mixed numeric/text column preserved as mixed VARCHAR
    assert cols_by_name["quantity_raw"]["logical_type"] == "mixed"

    # All-null column marked unknown
    assert cols_by_name["empty_notes"]["logical_type"] == "unknown"

    # Quality report checks
    q_resp = client.get(
        f"/api/v1/sessions/{sid}/datasets/{ds_id}/quality",
        headers=hdrs,
    )
    assert q_resp.status_code == 200
    q = q_resp.json()
    assert q["duplicate_row_count"] == 2
    assert 0.0 <= q["quality_score"] < 100.0
    check_ids = {f["check_id"] for f in q["findings"]}
    assert {
        "DQ_DUPLICATE_ROWS",
        "DQ_EMPTY_COLUMN",
        "DQ_MISSING_VALUES",
        "DQ_CONSTANT_COLUMN",
        "DQ_INVALID_NUMERIC",
        "DQ_INCONSISTENT_FORMATS",
        "DQ_SUSPICIOUS_DATES",
    }.issubset(check_ids)

    # Constant column must be informational, not error/critical
    const_finding = next(f for f in q["findings"] if f["check_id"] == "DQ_CONSTANT_COLUMN")
    assert const_finding["severity"] == "info"

    # Profile serialization must be strictly valid JSON (no NaN / Infinity)
    prof_resp = client.get(
        f"/api/v1/sessions/{sid}/datasets/{ds_id}/profile",
        headers=hdrs,
    )
    assert prof_resp.status_code == 200
    json.dumps(prof_resp.json(), allow_nan=False)


def test_boolean_datetime_and_numeric_descriptive_stats(client: TestClient) -> None:
    sess = client.post("/api/v1/sessions").json()
    sid = sess["session_id"]
    hdrs = {"X-Session-ID": sid, "X-Session-Token": sess["access_token"]}
    csv_bytes = (
        b"flag,created_at,amount\n"
        b"true,2025-01-01T10:00:00Z,10\n"
        b"false,2025-01-02T12:30:00Z,20\n"
        b"true,2025-01-03T15:45:00Z,30\n"
        b"false,2025-01-04T09:15:00Z,40\n"
    )
    resp = client.post(
        f"/api/v1/sessions/{sid}/datasets",
        headers=hdrs,
        files=[("files", ("typed_test.csv", csv_bytes, "text/csv"))],
    )
    assert resp.status_code == 201
    ds = resp.json()["uploaded"][0]
    cols = {c["column_name"]: c for c in ds["columns"]}
    assert cols["flag"]["logical_type"] == "boolean"
    assert cols["created_at"]["logical_type"] == "datetime"
    assert cols["amount"]["logical_type"] == "integer"

    prof = client.get(
        f"/api/v1/sessions/{sid}/datasets/{ds['dataset_id']}/profile",
        headers=hdrs,
    ).json()
    amount_prof = next(p for p in prof["column_profiles"] if p["column_name"] == "amount")
    stats = amount_prof["numeric_stats"]
    assert stats["count"] == 4
    assert stats["min"] == 10.0
    assert stats["max"] == 40.0
    assert stats["mean"] == 25.0
    assert stats["median"] == 25.0
    assert stats["sum"] == 100.0
