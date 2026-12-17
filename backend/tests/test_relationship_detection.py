"""Tests for multi-dataset relationship detection, cardinality classification, and risks."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

SAMPLE_DIR = Path(__file__).resolve().parents[2] / "sample_data"


def test_relationship_detection_cardinality_and_many_to_many_risk(client: TestClient) -> None:
    sess = client.post("/api/v1/sessions").json()
    sid = sess["session_id"]
    hdrs = {"X-Session-ID": sid, "X-Session-Token": sess["access_token"]}
    files = [
        ("files", (name, (SAMPLE_DIR / name).read_bytes(), "text/csv"))
        for name in ("sales.csv", "customers.csv", "products.csv")
    ]
    upload_resp = client.post(
        f"/api/v1/sessions/{sid}/datasets",
        headers=hdrs,
        files=files,
    )
    assert upload_resp.status_code == 201
    rels = upload_resp.json()["detected_relationships"]

    by_pair = {(r["left_table"], r["left_column"], r["right_table"], r["right_column"]): r for r in rels}
    cust_rel = by_pair.get(("sales", "customer_id", "customers", "customer_id")) or by_pair.get(
        ("customers", "customer_id", "sales", "customer_id")
    )
    prod_rel = by_pair.get(("sales", "product_id", "products", "product_id")) or by_pair.get(
        ("products", "product_id", "sales", "product_id")
    )
    assert cust_rel is not None
    assert cust_rel["confirmed"] is True
    assert cust_rel["cardinality"] in ("many_to_one", "one_to_many")
    assert cust_rel["confidence_score"] >= 0.8

    assert prod_rel is not None
    assert prod_rel["confirmed"] is True
    assert prod_rel["cardinality"] in ("many_to_one", "one_to_many")

    # Shared categorical 'region' must be flagged as unconfirmed many-to-many with join risk
    region_rel = by_pair.get(("sales", "region", "customers", "region")) or by_pair.get(
        ("customers", "region", "sales", "region")
    )
    assert region_rel is not None
    assert region_rel["cardinality"] == "many_to_many"
    assert region_rel["confirmed"] is False
    assert any("many-to-many" in risk.lower() for risk in region_rel["join_risks"])


def test_rejects_incompatible_types_and_handles_false_positives(client: TestClient) -> None:
    sess = client.post("/api/v1/sessions").json()
    sid = sess["session_id"]
    hdrs = {"X-Session-ID": sid, "X-Session-Token": sess["access_token"]}
    left_csv = b"id,amount,flag\n1,10.5,true\n2,20.5,false\n"
    right_csv = b"id,created_at,code\n99,2025-01-01,10\n100,2025-01-02,20\n"

    up = client.post(
        f"/api/v1/sessions/{sid}/datasets",
        headers=hdrs,
        files=[
            ("files", ("left_ds.csv", left_csv, "text/csv")),
            ("files", ("right_ds.csv", right_csv, "text/csv")),
        ],
    )
    assert up.status_code == 201
    # Zero overlap on 'id' (1,2 vs 99,100) -> no false-positive relationships detected
    assert up.json()["detected_relationships"] == []

    ds_map = {item["table_name"]: item["dataset_id"] for item in up.json()["uploaded"]}

    # Attempt manual relationship on incompatible types (float 'amount' vs date 'created_at')
    bad_rel = client.post(
        f"/api/v1/sessions/{sid}/relationships",
        headers=hdrs,
        json={
            "left_dataset_id": ds_map["left_ds"],
            "left_column": "amount",
            "right_dataset_id": ds_map["right_ds"],
            "right_column": "created_at",
            "confirmed": True,
        },
    )
    assert bad_rel.status_code == 400
    assert bad_rel.json()["error"]["code"] == "INCOMPATIBLE_JOIN_COLUMNS"
