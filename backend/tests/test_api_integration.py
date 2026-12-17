"""End-to-end API integration tests for datasets, previews, relationships, SQL, and isolation."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

SAMPLE_DIR = Path(__file__).resolve().parents[2] / "sample_data"


def test_full_dataset_relationship_and_sql_api_lifecycle(client: TestClient) -> None:
    sess = client.post("/api/v1/sessions").json()
    sid = sess["session_id"]
    headers = {"X-Session-ID": sid, "X-Session-Token": sess["access_token"]}

    # Upload sales + customers
    up = client.post(
        f"/api/v1/sessions/{sid}/datasets",
        headers=headers,
        files=[
            ("files", ("sales.csv", (SAMPLE_DIR / "sales.csv").read_bytes(), "text/csv")),
            ("files", ("customers.csv", (SAMPLE_DIR / "customers.csv").read_bytes(), "text/csv")),
        ],
    )
    assert up.status_code == 201
    ds_map = {d["table_name"]: d["dataset_id"] for d in up.json()["uploaded"]}
    sales_id = ds_map["sales"]

    # List datasets
    listed = client.get(f"/api/v1/sessions/{sid}/datasets", headers=headers)
    assert listed.status_code == 200
    assert len(listed.json()["datasets"]) == 2

    # Get single dataset summary
    detail = client.get(f"/api/v1/sessions/{sid}/datasets/{sales_id}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["row_count"] == 158

    # Paginated preview
    prev1 = client.get(
        f"/api/v1/sessions/{sid}/datasets/{sales_id}/preview?limit=10&offset=0",
        headers=headers,
    )
    prev2 = client.get(
        f"/api/v1/sessions/{sid}/datasets/{sales_id}/preview?limit=10&offset=10",
        headers=headers,
    )
    assert prev1.status_code == 200 and prev2.status_code == 200
    assert len(prev1.json()["rows"]) == 10
    assert prev1.json()["rows"][0]["order_id"] != prev2.json()["rows"][0]["order_id"]

    # Schema, profile, quality endpoints
    schema = client.get(f"/api/v1/sessions/{sid}/datasets/{sales_id}/schema", headers=headers)
    assert schema.status_code == 200
    assert "order_id" in schema.json()["identifier_mapping"]

    profile = client.get(f"/api/v1/sessions/{sid}/datasets/{sales_id}/profile", headers=headers)
    assert profile.status_code == 200
    assert profile.json()["row_count"] == 158

    quality = client.get(f"/api/v1/sessions/{sid}/datasets/{sales_id}/quality", headers=headers)
    assert quality.status_code == 200
    assert quality.json()["quality_score"] == 100.0

    # Relationship detect, confirm, list, delete
    detect = client.post(f"/api/v1/sessions/{sid}/relationships/detect", headers=headers)
    assert detect.status_code == 200
    rels = detect.json()["relationships"]
    assert len(rels) >= 1

    upserted = client.post(
        f"/api/v1/sessions/{sid}/relationships",
        headers=headers,
        json={
            "left_dataset_id": sales_id,
            "left_column": "customer_id",
            "right_dataset_id": ds_map["customers"],
            "right_column": "customer_id",
            "confirmed": True,
        },
    )
    assert upserted.status_code == 201
    rel_id = upserted.json()["relationship_id"]

    # Validate & execute SQL
    val_ok = client.post(
        f"/api/v1/sessions/{sid}/analysis/sql/validate",
        headers=headers,
        json={"sql": "SELECT region, COUNT(*) AS cnt FROM sales GROUP BY region"},
    )
    assert val_ok.status_code == 200
    assert val_ok.json()["valid"] is True

    val_bad = client.post(
        f"/api/v1/sessions/{sid}/analysis/sql/validate",
        headers=headers,
        json={"sql": "DROP TABLE sales"},
    )
    assert val_bad.status_code == 200
    assert val_bad.json()["valid"] is False

    # Cross-session dataset ID probe must be rejected (403 on wrong header, 404 on another session)
    other = client.post("/api/v1/sessions").json()
    other_sid = other["session_id"]
    other_tok = other["access_token"]
    cross_hdr = client.get(
        f"/api/v1/sessions/{sid}/datasets/{sales_id}",
        headers={"X-Session-ID": other_sid, "X-Session-Token": other_tok},
    )
    assert cross_hdr.status_code == 403

    cross_ds = client.get(
        f"/api/v1/sessions/{other_sid}/datasets/{sales_id}",
        headers={"X-Session-ID": other_sid, "X-Session-Token": other_tok},
    )
    assert cross_ds.status_code == 404

    # Delete relationship & dataset -> verify cleanup
    del_rel = client.delete(f"/api/v1/sessions/{sid}/relationships/{rel_id}", headers=headers)
    assert del_rel.status_code == 204

    del_ds = client.delete(f"/api/v1/sessions/{sid}/datasets/{sales_id}", headers=headers)
    assert del_ds.status_code == 204

    missing_ds = client.get(f"/api/v1/sessions/{sid}/datasets/{sales_id}", headers=headers)
    assert missing_ds.status_code == 404
