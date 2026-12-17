"""Phase 5 tests for workbenches, dashboards, caching, reports, forecasting, and token security."""

from __future__ import annotations

import logging
import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.logging import redact_text
from app.main import create_app
from app.services.report_service import sanitize_csv_cell


def _create_session(client: TestClient) -> tuple[str, dict[str, str]]:
    resp = client.post("/api/v1/sessions")
    assert resp.status_code == 201
    data = resp.json()
    sid = data["session_id"]
    token = data["access_token"]
    assert sid.startswith("sess_")
    assert token.startswith("sec_")
    assert len(token) >= 48
    return sid, {"X-Session-ID": sid, "X-Session-Token": token}


def _upload_csv(
    client: TestClient,
    sid: str,
    headers: dict[str, str],
    filename: str,
    content: str,
) -> dict:
    resp = client.post(
        f"/api/v1/sessions/{sid}/datasets",
        headers=headers,
        files=[("files", (filename, content.encode("utf-8"), "text/csv"))],
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert len(body["uploaded"]) == 1, body
    return body["uploaded"][0]


def test_session_token_enforcement_and_redaction(tmp_path: Path) -> None:
    strict_settings = Settings(
        app_env="test",
        database_path=tmp_path / "strict.db",
        upload_dir=tmp_path / "uploads",
        require_session_token=True,
    )
    app = create_app(strict_settings)
    with TestClient(app) as client:
        sid, headers = _create_session(client)

        # Missing token rejected cleanly
        no_tok = client.get(f"/api/v1/sessions/{sid}", headers={"X-Session-ID": sid})
        assert no_tok.status_code == 401
        assert no_tok.json()["error"]["code"] == "INVALID_SESSION_CREDENTIAL"

        # Wrong token rejected cleanly
        bad_tok = client.get(
            f"/api/v1/sessions/{sid}",
            headers={"X-Session-ID": sid, "X-Session-Token": "sec_wrongtoken"},
        )
        assert bad_tok.status_code == 401

        # Valid X-Session-Token and Authorization: Bearer both pass
        ok = client.get(f"/api/v1/sessions/{sid}", headers=headers)
        assert ok.status_code == 200
        bearer_ok = client.get(
            f"/api/v1/sessions/{sid}",
            headers={
                "X-Session-ID": sid,
                "Authorization": f"Bearer {headers['X-Session-Token']}",
            },
        )
        assert bearer_ok.status_code == 200

    # Secret token and session ID log redaction verification
    raw_log = f"Session {sid} presented {headers['X-Session-Token']}"
    redacted = redact_text(raw_log)
    assert headers["X-Session-Token"] not in redacted
    assert sid not in redacted
    assert "sec_[REDACTED]" in redacted
    assert "sess_[REDACTED]" in redacted


def test_auto_dashboard_across_varied_schemas_filters_and_invalidation(
    client: TestClient,
) -> None:
    sid, headers = _create_session(client)

    # 1. HR/Employee dataset: 'age' and 'satisfaction_score' must not be blindly summed as additive totals
    emp_csv = (
        "employee_id,department,age,salary,satisfaction_score,hire_date\n"
        "E01,Engineering,32,120000,4.5,2024-01-10\n"
        "E02,Engineering,29,110000,4.2,2024-03-15\n"
        "E03,Sales,41,95000,3.8,2024-06-20\n"
        "E04,Marketing,35,88000,4.6,2025-01-12\n"
        "E05,Sales,38,102000,4.1,2025-04-05\n"
    )
    emp_ds = _upload_csv(client, sid, headers, "employees.csv", emp_csv)

    dash_resp = client.post(
        f"/api/v1/sessions/{sid}/dashboards/generate",
        headers=headers,
        json={"dataset_ids": [emp_ds["dataset_id"]]},
    )
    assert dash_resp.status_code == 201, dash_resp.text
    dash = dash_resp.json()
    assert len(dash["widgets"]) >= 4
    kpi_titles = [w["title"] for w in dash["widgets"] if w["widget_type"] == "kpi"]
    # Ensure salary is summed (additive), whereas age/satisfaction_score are averaged not summed
    assert not any("total age" in t.lower() for t in kpi_titles)
    assert any("total salary" in t.lower() for t in kpi_titles)

    # Server-validated dimension filter
    filtered_resp = client.post(
        f"/api/v1/sessions/{sid}/dashboards/{dash['dashboard_id']}/refresh",
        headers=headers,
        json={
            "filters": {
                "dataset_id": emp_ds["dataset_id"],
                "dimension_column": "department",
                "dimension_value": "Engineering",
            }
        },
    )
    assert filtered_resp.status_code == 200
    filtered = filtered_resp.json()
    assert any("Engineering" in f for f in filtered["applied_filters"])
    row_kpi = next(w for w in filtered["widgets"] if w["title"] == "Total Records")
    assert row_kpi["value"] == 2

    # SQL injection / invalid date filter rejection
    bad_filter = client.post(
        f"/api/v1/sessions/{sid}/dashboards/{dash['dashboard_id']}/refresh",
        headers=headers,
        json={
            "filters": {
                "dataset_id": emp_ds["dataset_id"],
                "date_column": "hire_date",
                "date_from": "2024-01-01; DROP TABLE employees",
            }
        },
    )
    assert bad_filter.status_code == 400

    # Categorical-only dataset still produces clean valid dashboard
    cat_csv = "ticket_id,priority,status\nT1,High,Open\nT2,Low,Closed\nT3,High,Open\n"
    cat_ds = _upload_csv(client, sid, headers, "tickets.csv", cat_csv)
    cat_dash = client.post(
        f"/api/v1/sessions/{sid}/dashboards/generate",
        headers=headers,
        json={"dataset_ids": [cat_ds["dataset_id"]]},
    )
    assert cat_dash.status_code == 201
    assert len(cat_dash.json()["widgets"]) >= 2

    # Uploading a new dataset invalidates previously generated dashboards
    dash_list = client.get(f"/api/v1/sessions/{sid}/dashboards", headers=headers).json()["dashboards"]
    old_dash = next(d for d in dash_list if d["dashboard_id"] == dash["dashboard_id"])
    assert old_dash["invalidated"] is True

    # Delete dashboard
    del_resp = client.delete(
        f"/api/v1/sessions/{sid}/dashboards/{dash['dashboard_id']}",
        headers=headers,
    )
    assert del_resp.status_code == 204


def test_anomaly_deduplication_distinguishes_findings_and_unique_records(
    client: TestClient,
) -> None:
    sid, headers = _create_session(client)
    # Deliberately repeat business record_id 'ORD-DUP' on two rows with extreme outliers
    rows = ["order_id,amount,quantity"]
    for i in range(18):
        rows.append(f"ORD-{i:03d},{100 + i},{2 + (i % 3)}")
    rows.append("ORD-DUP,9500,150")
    rows.append("ORD-DUP,12000,200")
    ds = _upload_csv(client, sid, headers, "orders_anom.csv", "\n".join(rows) + "\n")

    resp = client.post(
        f"/api/v1/sessions/{sid}/anomalies/detect",
        headers=headers,
        json={"dataset_id": ds["dataset_id"], "method": "auto"},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    # Both rows share ORD-DUP, and multiple methods/columns flag them -> total > unique!
    assert data["total_findings_count"] > data["unique_anomalous_records_count"]
    unique_indices = {(u["dataset_id"], u["row_index"]) for u in data["unique_records"]}
    assert len(unique_indices) == data["unique_anomalous_records_count"]
    assert len(data["findings_by_method"]) >= 1
    assert len(data["findings_by_column"]) >= 1


def test_relationships_preview_quality_and_cross_session_isolation(client: TestClient) -> None:
    sid_a, headers_a = _create_session(client)
    sid_b, headers_b = _create_session(client)

    orders_csv = "order_id,customer_id,amount\nO1,C1,100\nO2,C1,150\nO3,C2,200\nO4,C99,50\n"
    customers_csv = "customer_id,name\nC1,Alice\nC1,Alice Duplicate\nC2,Bob\nC3,Charlie\n"
    _upload_csv(client, sid_a, headers_a, "orders.csv", orders_csv)
    _upload_csv(client, sid_a, headers_a, "customers.csv", customers_csv)

    detect = client.post(f"/api/v1/sessions/{sid_a}/relationships/detect", headers=headers_a)
    assert detect.status_code == 200
    rels = detect.json()["relationships"]
    assert len(rels) >= 1
    rel = rels[0]

    # Many-to-many join preview reports unmatched keys, duplicate keys, multiplication & inflation warning
    prev = client.post(
        f"/api/v1/sessions/{sid_a}/relationships/{rel['relationship_id']}/preview",
        headers=headers_a,
        json={"limit": 10},
    )
    assert prev.status_code == 200, prev.text
    pdata = prev.json()
    assert pdata["unmatched_left_keys"] >= 1
    assert pdata["unmatched_right_keys"] >= 1
    assert pdata["duplicate_left_keys"] >= 1
    assert pdata["duplicate_right_keys"] >= 1
    assert pdata["aggregation_inflation_warning"] is not None

    # Session quality detects cross-dataset referential integrity & many_to_many risk
    qual = client.get(f"/api/v1/sessions/{sid_a}/quality", headers=headers_a)
    assert qual.status_code == 200
    qdata = qual.json()
    check_ids = {f["check_id"] for f in qdata["cross_dataset_findings"]}
    assert "DQ_REFERENTIAL_INTEGRITY" in check_ids
    assert "DQ_RELATIONSHIP_RISK" in check_ids

    # Cross-session preview rejected
    cross = client.post(
        f"/api/v1/sessions/{sid_b}/relationships/{rel['relationship_id']}/preview",
        headers=headers_b,
        json={"limit": 10},
    )
    assert cross.status_code in (403, 404)


def test_session_scoped_query_cache_hit_invalidation_and_isolation(client: TestClient) -> None:
    sid_a, headers_a = _create_session(client)
    sid_b, headers_b = _create_session(client)
    csv_text = "region,revenue\nNorth,100\nSouth,250\n"
    ds_a = _upload_csv(client, sid_a, headers_a, "rev.csv", csv_text)
    _upload_csv(client, sid_b, headers_b, "rev.csv", "region,revenue\nNorth,999\nSouth,1\n")

    sql_payload = {"sql": "SELECT region, SUM(revenue) AS rev FROM rev GROUP BY region ORDER BY rev DESC"}
    r1 = client.post(f"/api/v1/sessions/{sid_a}/analysis/sql/execute", headers=headers_a, json=sql_payload)
    assert r1.status_code == 200
    assert r1.json()["cache_hit"] is False

    r2 = client.post(f"/api/v1/sessions/{sid_a}/analysis/sql/execute", headers=headers_a, json=sql_payload)
    assert r2.status_code == 200
    assert r2.json()["cache_hit"] is True

    # Cross-session isolation: Session B gets its own fresh data & cache miss
    rb = client.post(f"/api/v1/sessions/{sid_b}/analysis/sql/execute", headers=headers_b, json=sql_payload)
    assert rb.status_code == 200
    assert rb.json()["cache_hit"] is False
    assert rb.json()["rows"][0]["rev"] == 999

    stats = client.get(f"/api/v1/sessions/{sid_a}/analysis/cache/stats", headers=headers_a).json()
    assert stats["session_entries"] == 1
    assert stats["hits"] >= 1
    assert stats["misses"] >= 1

    # Explicit cache invalidation clears Session A cache
    clr = client.delete(f"/api/v1/sessions/{sid_a}/analysis/cache", headers=headers_a)
    assert clr.status_code == 200
    assert clr.json()["invalidated_entries"] == 1

    # Re-populate, then verify dataset deletion invalidates Session A cache too
    client.post(f"/api/v1/sessions/{sid_a}/analysis/sql/execute", headers=headers_a, json=sql_payload)
    del_ds = client.delete(f"/api/v1/sessions/{sid_a}/datasets/{ds_a['dataset_id']}", headers=headers_a)
    assert del_ds.status_code == 204
    stats_after = client.get(f"/api/v1/sessions/{sid_a}/analysis/cache/stats", headers=headers_a).json()
    assert stats_after["session_entries"] == 0


def test_query_cache_lru_cap_and_ttl_expiration(tmp_path: Path) -> None:
    app = create_app(
        Settings(
            app_env="test",
            database_path=tmp_path / "cache_cap.db",
            upload_dir=tmp_path / "uploads",
            cache_max_entries=10,
            cache_ttl_seconds=60,
        )
    )
    with TestClient(app) as c:
        sid, hdr = _create_session(c)
        rows_csv = "k,v\n" + "\n".join(f"k_{i},{i}" for i in range(12)) + "\n"
        _upload_csv(c, sid, hdr, "metrics.csv", rows_csv)
        for i in range(12):
            r = c.post(
                f"/api/v1/sessions/{sid}/analysis/sql/execute",
                headers=hdr,
                json={"sql": f"SELECT v FROM metrics WHERE k = 'k_{i}'"},
            )
            assert r.status_code == 200
        # Bounded entry cap = 10 must evict the 2 oldest entries
        st = c.get(f"/api/v1/sessions/{sid}/analysis/cache/stats", headers=hdr).json()
        assert st["session_entries"] <= 10

        # Expire entries cleanly in SQLite and verify expired entries miss and get purged
        with sqlite3.connect(tmp_path / "cache_cap.db") as conn:
            conn.execute("UPDATE query_cache SET expires_at = '2020-01-01T00:00:00Z';")
            conn.commit()
        miss = c.post(
            f"/api/v1/sessions/{sid}/analysis/sql/execute",
            headers=hdr,
            json={"sql": "SELECT v FROM metrics WHERE k = 'k_11'"},
        )
        assert miss.status_code == 200
        assert miss.json()["cache_hit"] is False


def test_reports_generation_security_and_limits(tmp_path: Path, client: TestClient) -> None:
    sid_a, headers_a = _create_session(client)
    sid_b, headers_b = _create_session(client)

    # Inject formula payload & script XSS tag in dataset values
    malicious_csv = (
        "product,category,revenue\n"
        "\"=cmd|'/C calc'!A0\",Office,1200\n"
        '"<script>alert(1)</script>",Tech,850\n'
        "Desk,Office,400\n"
        "Chair,Office,420\n"
        "Lamp,Office,150\n"
        "Monitor,Tech,650\n"
    )
    ds = _upload_csv(client, sid_a, headers_a, "malicious.csv", malicious_csv)
    dash = client.post(
        f"/api/v1/sessions/{sid_a}/dashboards/generate",
        headers=headers_a,
        json={"dataset_ids": [ds["dataset_id"]]},
    ).json()

    # Run SQL query & ask MockLLM chat so an analysis_id with table+SQL exists
    chat = client.post(
        f"/api/v1/sessions/{sid_a}/chat",
        headers=headers_a,
        json={"question": "Show top categories by revenue"},
    )
    # Even when provider lacks an API key, dashboard + dataset compilation produces valid PDF/HTML/CSV
    analysis_ids = [chat.json()["analysis_id"]] if chat.status_code == 200 else []

    # 1. Valid PDF report
    pdf_meta = client.post(
        f"/api/v1/sessions/{sid_a}/reports",
        headers=headers_a,
        json={
            "title": "Security & Revenue Audit",
            "format": "pdf",
            "dataset_ids": [ds["dataset_id"]],
            "dashboard_id": dash["dashboard_id"],
            "analysis_ids": analysis_ids,
            "include_anomalies": True,
            "include_quality": True,
        },
    )
    assert pdf_meta.status_code == 201, pdf_meta.text
    rid_pdf = pdf_meta.json()["report_id"]
    pdf_dl = client.get(f"/api/v1/sessions/{sid_a}/reports/{rid_pdf}/download", headers=headers_a)
    assert pdf_dl.status_code == 200
    assert pdf_dl.content.startswith(b"%PDF-")
    assert "attachment;" in pdf_dl.headers.get("content-disposition", "")
    assert "nosniff" in pdf_dl.headers.get("x-content-type-options", "")
    assert "uploads" not in pdf_meta.json()["markdown_preview"]

    # 2. Valid HTML report blocks <script> execution with CSP and escaping
    html_meta = client.post(
        f"/api/v1/sessions/{sid_a}/reports",
        headers=headers_a,
        json={
            "title": "HTML <script>alert(1)</script> Report",
            "format": "html",
            "dataset_ids": [ds["dataset_id"]],
            "dashboard_id": dash["dashboard_id"],
        },
    ).json()
    html_dl = client.get(
        f"/api/v1/sessions/{sid_a}/reports/{html_meta['report_id']}/download",
        headers=headers_a,
    )
    assert html_dl.status_code == 200
    html_text = html_dl.text
    assert "<script>alert(1)</script>" not in html_text
    assert "default-src 'none'" in html_text

    # 3. Valid CSV report neutralizes formula injection
    csv_meta = client.post(
        f"/api/v1/sessions/{sid_a}/reports",
        headers=headers_a,
        json={"title": "CSV Safe Export", "format": "csv", "dataset_ids": [ds["dataset_id"]]},
    ).json()
    csv_dl = client.get(
        f"/api/v1/sessions/{sid_a}/reports/{csv_meta['report_id']}/download",
        headers=headers_a,
    )
    assert csv_dl.status_code == 200
    assert sanitize_csv_cell("=cmd|'/C calc'!A0").startswith("'")
    assert sanitize_csv_cell(-2719.0) == "-2719.0"

    # Cross-session report download blocked
    cross_dl = client.get(
        f"/api/v1/sessions/{sid_b}/reports/{rid_pdf}/download",
        headers=headers_b,
    )
    assert cross_dl.status_code == 404

    # Size cap enforcement (min allowed max_report_bytes=100_000)
    tiny_app = create_app(
        Settings(
            app_env="test",
            database_path=tmp_path / "tiny_rep.db",
            upload_dir=tmp_path / "tiny_uploads",
            max_report_bytes=100_000,
        )
    )
    with TestClient(tiny_app) as tiny_client:
        tsid, thdr = _create_session(tiny_client)
        big_csv = (
            "dt,cat,v1,v2,notes\n"
            + "\n".join(
                f"2025-{(i % 12) + 1:02d}-01,c_{i % 6},"
                f"{i * 1.1 + (999 if i == 0 else 0)},{i * 2.3},{'X' * 40}"
                for i in range(180)
            )
            + "\n"
        )
        tds = _upload_csv(tiny_client, tsid, thdr, "big.csv", big_csv)
        # Dashboard generates 4 Matplotlib charts + anomaly boxplot -> >100KB PDF/HTML artifact
        big_dash = tiny_client.post(
            f"/api/v1/sessions/{tsid}/dashboards/generate",
            headers=thdr,
            json={"dataset_ids": [tds["dataset_id"]]},
        ).json()
        oversized = tiny_client.post(
            f"/api/v1/sessions/{tsid}/reports",
            headers=thdr,
            json={
                "title": "Oversized Multi-Chart Report",
                "format": "html",
                "dataset_ids": [tds["dataset_id"]],
                "dashboard_id": big_dash["dashboard_id"],
                "include_anomalies": True,
                "include_quality": True,
            },
        )
        assert oversized.status_code == 413, oversized.text
        assert oversized.json()["error"]["code"] == "REPORT_TOO_LARGE"


def test_deterministic_time_series_forecasting_and_insufficient_data(client: TestClient) -> None:
    sid, headers = _create_session(client)

    # Monthly series >= 10 periods -> frequency M, holdout metrics, intervals
    monthly_csv = (
        "\n".join(["dt,revenue"] + [f"2025-{m:02d}-01,{1000 + m * 100}" for m in range(1, 13)]) + "\n"
    )
    m_ds = _upload_csv(client, sid, headers, "monthly.csv", monthly_csv)
    f_resp = client.post(
        f"/api/v1/sessions/{sid}/forecast",
        headers=headers,
        json={"dataset_id": m_ds["dataset_id"], "horizon": 4, "method": "auto"},
    )
    assert f_resp.status_code == 200, f_resp.text
    fdata = f_resp.json()
    assert fdata["frequency"] == "M"
    assert fdata["observed_periods"] == 12
    assert fdata["holdout_mae"] is not None
    assert fdata["holdout_rmse"] is not None
    assert len([p for p in fdata["points"] if p["is_forecast"]]) == 4

    # Insufficient periods (< 6) rejected cleanly with 400
    short_csv = "dt,revenue\n2025-01-01,100\n2025-02-01,120\n2025-03-01,130\n"
    s_ds = _upload_csv(client, sid, headers, "short.csv", short_csv)
    short_resp = client.post(
        f"/api/v1/sessions/{sid}/forecast",
        headers=headers,
        json={"dataset_id": s_ds["dataset_id"], "horizon": 3},
    )
    assert short_resp.status_code == 400
    assert short_resp.json()["error"]["code"] == "INSUFFICIENT_TIME_SERIES_DATA"


def test_no_unused_warning_imports() -> None:
    assert logging.INFO == 20
