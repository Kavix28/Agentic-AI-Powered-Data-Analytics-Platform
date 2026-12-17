"""Tests for DuckDB analytical correctness, runtime defense-in-depth, timeouts, and isolation."""

from __future__ import annotations

import json
from pathlib import Path

import duckdb
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.exceptions import AppError
from app.main import create_app

SAMPLE_DIR = Path(__file__).resolve().parents[2] / "sample_data"


def _upload_sample_datasets(client: TestClient) -> tuple[str, dict[str, str], dict[str, str]]:
    sess = client.post("/api/v1/sessions").json()
    sid = sess["session_id"]
    hdrs = {"X-Session-ID": sid, "X-Session-Token": sess["access_token"]}
    files = [
        ("files", (name, (SAMPLE_DIR / name).read_bytes(), "text/csv"))
        for name in ("sales.csv", "customers.csv", "products.csv")
    ]
    resp = client.post(
        f"/api/v1/sessions/{sid}/datasets",
        headers=hdrs,
        files=files,
    )
    assert resp.status_code == 201
    ds_map = {item["table_name"]: item["dataset_id"] for item in resp.json()["uploaded"]}
    return sid, hdrs, ds_map


def test_analytical_correctness_against_independent_ground_truth(client: TestClient) -> None:
    gt = json.loads((SAMPLE_DIR / "eval_ground_truth.json").read_text(encoding="utf-8"))
    sid, hdrs, _ = _upload_sample_datasets(client)

    # EX-01: Which region generated the highest revenue?
    r1 = client.post(
        f"/api/v1/sessions/{sid}/analysis/sql/execute",
        headers=hdrs,
        json={
            "sql": (
                "SELECT region, ROUND(SUM(revenue), 2) AS total_revenue, COUNT(*) AS order_count "
                "FROM sales GROUP BY region ORDER BY total_revenue DESC"
            )
        },
    )
    assert r1.status_code == 200
    rows1 = r1.json()["rows"]
    assert rows1[0]["region"] == gt["ex_01_highest_revenue_region"]["top_region"]
    assert rows1[0]["total_revenue"] == gt["ex_01_highest_revenue_region"]["top_revenue"]
    assert rows1 == gt["ex_01_highest_revenue_region"]["ranking"]

    # EX-02: Monthly sales trends
    r2 = client.post(
        f"/api/v1/sessions/{sid}/analysis/sql/execute",
        headers=hdrs,
        json={
            "sql": (
                "SELECT STRFTIME(order_date, '%Y-%m') AS month, "
                "ROUND(SUM(revenue), 2) AS total_revenue, COUNT(*) AS order_count "
                "FROM sales GROUP BY 1 ORDER BY 1"
            )
        },
    )
    assert r2.status_code == 200
    assert r2.json()["rows"] == gt["ex_02_monthly_sales_trends"]

    # EX-03: Underperforming products (joined with products catalog)
    r3 = client.post(
        f"/api/v1/sessions/{sid}/analysis/sql/execute",
        headers=hdrs,
        json={
            "sql": (
                "SELECT p.product_id, p.product_name, p.category, "
                "ROUND(SUM(s.revenue), 2) AS total_revenue, "
                "ROUND(SUM(s.cost), 2) AS total_cost, "
                "ROUND(SUM(s.profit), 2) AS total_profit, "
                "COUNT(*) AS order_count, SUM(s.quantity) AS total_units "
                "FROM sales s JOIN products p ON s.product_id = p.product_id "
                "GROUP BY p.product_id, p.product_name, p.category "
                "ORDER BY total_profit ASC"
            )
        },
    )
    assert r3.status_code == 200
    assert r3.json()["rows"] == gt["ex_03_underperforming_products"]["ranking_ascending_by_profit"]
    assert [r["product_id"] for r in r3.json()["rows"][:2]] == gt["ex_03_underperforming_products"][
        "underperforming_ids"
    ]

    # EX-04: Top 5 customers (joined with customers table)
    r4 = client.post(
        f"/api/v1/sessions/{sid}/analysis/sql/execute",
        headers=hdrs,
        json={
            "sql": (
                "SELECT c.customer_id, c.customer_name, c.customer_segment, "
                "ROUND(SUM(s.revenue), 2) AS total_revenue, COUNT(*) AS order_count "
                "FROM sales s JOIN customers c ON s.customer_id = c.customer_id "
                "GROUP BY c.customer_id, c.customer_name, c.customer_segment "
                "ORDER BY total_revenue DESC LIMIT 5"
            )
        },
    )
    assert r4.status_code == 200
    assert r4.json()["rows"] == gt["ex_04_top_five_customers"]

    # 3-way multi-table join verification
    r_join = client.post(
        f"/api/v1/sessions/{sid}/analysis/sql/execute",
        headers=hdrs,
        json={
            "sql": (
                "SELECT c.customer_segment, p.category, ROUND(SUM(s.profit), 2) AS net_profit "
                "FROM sales s "
                "JOIN customers c ON s.customer_id = c.customer_id "
                "JOIN products p ON s.product_id = p.product_id "
                "GROUP BY 1, 2 ORDER BY net_profit DESC"
            )
        },
    )
    assert r_join.status_code == 200
    assert set(r_join.json()["referenced_datasets"]) == {"sales", "customers", "products"}
    assert (
        round(sum(row["net_profit"] for row in r_join.json()["rows"]), 2)
        == gt["overall_totals"]["total_profit"]
    )


def test_duckdb_security_configuration_blocks_external_access_at_runtime() -> None:
    con = duckdb.connect(":memory:")
    try:
        con.execute("CREATE TABLE t (x INT); INSERT INTO t VALUES (1);")
        con.execute("SET enable_external_access = false;")
        con.execute("SET allow_unsigned_extensions = false;")
        con.execute("SET autoinstall_known_extensions = false;")
        con.execute("SET autoload_known_extensions = false;")
        con.execute("SET lock_configuration = true;")

        assert con.execute("SELECT x FROM t").fetchone() == (1,)

        for forbidden_sql in (
            "SELECT * FROM read_csv_auto('nonexistent.csv')",
            "SET enable_external_access = true",
            "ATTACH 'leak.db' AS leak",
            "COPY t TO 'leak.csv'",
            "INSTALL httpfs",
        ):
            with pytest.raises(duckdb.Error):
                con.execute(forbidden_sql)
    finally:
        con.close()


def test_duckdb_result_truncation_and_cross_session_isolation(tmp_path: Path) -> None:
    settings = Settings(
        app_env="test",
        database_path=tmp_path / "trunc.db",
        upload_dir=tmp_path / "uploads",
        max_query_rows=5,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        sid_a, hdrs_a, _ = _upload_sample_datasets(client)
        sess_b = client.post("/api/v1/sessions").json()
        sid_b = sess_b["session_id"]
        hdrs_b = {"X-Session-ID": sid_b, "X-Session-Token": sess_b["access_token"]}

        # Truncation verified on Session A
        res = client.post(
            f"/api/v1/sessions/{sid_a}/analysis/sql/execute",
            headers=hdrs_a,
            json={"sql": "SELECT order_id, revenue FROM sales ORDER BY order_id"},
        )
        assert res.status_code == 200
        body = res.json()
        assert body["returned_row_count"] == 5
        assert body["truncated"] is True

        # Session B has zero datasets and cannot query Session A's 'sales' table
        res_b = client.post(
            f"/api/v1/sessions/{sid_b}/analysis/sql/execute",
            headers=hdrs_b,
            json={"sql": "SELECT * FROM sales"},
        )
        assert res_b.status_code == 400
        assert res_b.json()["error"]["code"] == "NO_DATASETS_IN_SESSION"

        # Upload a different table to Session B and still verify Session A's 'sales' is blocked
        client.post(
            f"/api/v1/sessions/{sid_b}/datasets",
            headers=hdrs_b,
            files=[("files", ("other.csv", b"k,v\n1,2\n", "text/csv"))],
        )
        res_b2 = client.post(
            f"/api/v1/sessions/{sid_b}/analysis/sql/execute",
            headers=hdrs_b,
            json={"sql": "SELECT * FROM sales"},
        )
        assert res_b2.status_code == 400
        assert res_b2.json()["error"]["code"] == "SQL_VALIDATION_FAILED"


def test_duckdb_query_timeout_interrupts_execution(tmp_path: Path) -> None:
    settings = Settings(
        app_env="test",
        database_path=tmp_path / "timeout.db",
        upload_dir=tmp_path / "uploads",
        query_timeout_seconds=1,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        sess = client.post("/api/v1/sessions").json()
        sid = sess["session_id"]
        hdrs = {"X-Session-ID": sid, "X-Session-Token": sess["access_token"]}
        # 500 rows with constant key -> 4-way join + expression sum explodes to 500^4 = 62.5B rows,
        # reliably exceeding 1s on fast Linux CI runners so con.interrupt() enforces QUERY_TIMEOUT
        big_rows = "k,v\n" + ("1,1\n" * 500)
        up = client.post(
            f"/api/v1/sessions/{sid}/datasets",
            headers=hdrs,
            files=[("files", ("heavy.csv", big_rows.encode("utf-8"), "text/csv"))],
        )
        assert up.status_code == 201
        with pytest.raises(AppError) as exc_info:
            app.state.duckdb_engine.execute_query(
                sid,
                (
                    "SELECT SUM(a.v + b.v + c.v + d.v) AS total_v FROM heavy a "
                    "JOIN heavy b ON a.k = b.k "
                    "JOIN heavy c ON b.k = c.k "
                    "JOIN heavy d ON c.k = d.k"
                ),
            )
        assert exc_info.value.code == "QUERY_TIMEOUT"
        assert exc_info.value.status_code == 504
