"""Tests for streaming CSV ingestion, validation, sanitization, and cleanup."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


def _create_session(client: TestClient) -> tuple[str, dict[str, str]]:
    sess = client.post("/api/v1/sessions").json()
    sid = sess["session_id"]
    return sid, {"X-Session-ID": sid, "X-Session-Token": sess["access_token"]}


def test_single_and_multi_csv_upload_with_bom_and_quoted_commas(client: TestClient) -> None:
    sid, hdrs = _create_session(client)
    # UTF-8 BOM + quoted commas + duplicate headers + SQL keyword header
    bom_csv = (
        '\ufeff"Order ID","Select","Amount","Amount"\n'
        '"1","North, UK",100.5,10\n'
        '"2","South, ""HQ""",200.0,20\n'
    ).encode("utf-8")

    resp = client.post(
        f"/api/v1/sessions/{sid}/datasets",
        headers=hdrs,
        files=[("files", ("orders_data.csv", bom_csv, "text/csv"))],
    )
    assert resp.status_code == 201
    body = resp.json()
    assert len(body["uploaded"]) == 1
    assert body["failed"] == []

    ds = body["uploaded"][0]
    assert ds["table_name"] == "orders_data"
    assert ds["row_count"] == 2
    assert ds["column_count"] == 4
    col_names = [c["column_name"] for c in ds["columns"]]
    assert col_names == ["order_id", "select_col", "amount", "amount_2"]
    assert ds["preview_rows"][0]["Select"] == "North, UK"
    assert ds["preview_rows"][1]["Select"] == 'South, "HQ"'


def test_multi_file_partial_success_reports_uploaded_and_failed(client: TestClient) -> None:
    sid, hdrs = _create_session(client)
    good_csv = b"id,name\n1,Alice\n2,Bob\n"
    bad_csv = b"id,name\n1,Alice\n2\n"  # Malformed missing column on row 3

    resp = client.post(
        f"/api/v1/sessions/{sid}/datasets",
        headers=hdrs,
        files=[
            ("files", ("good.csv", good_csv, "text/csv")),
            ("files", ("bad.csv", bad_csv, "text/csv")),
        ],
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["upload_mode"] == "partial_success"
    assert len(data["uploaded"]) == 1
    assert data["uploaded"][0]["table_name"] == "good"
    assert len(data["failed"]) == 1
    assert data["failed"][0]["filename"] == "bad.csv"
    assert data["failed"][0]["code"] == "INVALID_CSV"


def test_rejects_empty_binary_malformed_extension_and_traversal_uploads(
    test_settings: Settings,
) -> None:
    app = create_app(test_settings)
    with TestClient(app) as client:
        sid, hdrs = _create_session(client)
        upload_dir = app.state.file_store.session_dir(sid)

        cases = [
            ("empty.csv", b"", "INVALID_CSV"),
            ("header_only.csv", b"col1,col2\n", "INVALID_CSV"),
            ("binary.csv", b"a,b\n1,\x00\x01\x02\n", "INVALID_CSV"),
            ("notes.txt", b"a,b\n1,2\n", "INVALID_CSV"),
            ("malformed.csv", b"a,b\n1,2\n3,4,5\n", "INVALID_CSV"),
        ]
        for fname, content, expected_code in cases:
            resp = client.post(
                f"/api/v1/sessions/{sid}/datasets",
                headers=hdrs,
                files=[("files", (fname, content, "text/csv"))],
            )
            assert resp.status_code == 400
            assert resp.json()["error"]["code"] == expected_code

        # Path traversal filename must still store strictly inside session dir using UUID
        trav = client.post(
            f"/api/v1/sessions/{sid}/datasets",
            headers=hdrs,
            files=[("files", ("../../outside/evil.csv", b"a,b\n1,2\n", "text/csv"))],
        )
        assert trav.status_code == 201
        stored_files = list(upload_dir.glob("*"))
        assert len(stored_files) == 1
        assert stored_files[0].suffix == ".csv"
        assert not (Path(test_settings.upload_dir) / "outside").exists()


def test_rejects_oversized_upload_during_stream_and_cleans_temp_file(tmp_path: Path) -> None:
    tiny_settings = Settings(
        app_env="test",
        database_path=tmp_path / "tiny.db",
        upload_dir=tmp_path / "uploads",
        max_upload_size_mb=1,
    )
    app = create_app(tiny_settings)
    with TestClient(app) as client:
        sid, hdrs = _create_session(client)
        payload = b"id,text\n" + (b"1," + b"x" * 1024 + b"\n") * 1200  # > 1 MB
        resp = client.post(
            f"/api/v1/sessions/{sid}/datasets",
            headers=hdrs,
            files=[("files", ("big.csv", payload, "text/csv"))],
        )
        assert resp.status_code == 413
        assert resp.json()["error"]["code"] == "FILE_TOO_LARGE"
        sess_dir = app.state.file_store.session_dir(sid)
        assert list(sess_dir.glob("*")) == []


def test_duplicate_dataset_content_is_rejected_in_same_session(client: TestClient) -> None:
    sid, hdrs = _create_session(client)
    csv_bytes = b"id,value\n1,10\n2,20\n"
    r1 = client.post(
        f"/api/v1/sessions/{sid}/datasets",
        headers=hdrs,
        files=[("files", ("first.csv", csv_bytes, "text/csv"))],
    )
    assert r1.status_code == 201

    r2 = client.post(
        f"/api/v1/sessions/{sid}/datasets",
        headers=hdrs,
        files=[("files", ("copy.csv", csv_bytes, "text/csv"))],
    )
    assert r2.status_code == 409
    assert r2.json()["error"]["code"] == "DUPLICATE_DATASET"
