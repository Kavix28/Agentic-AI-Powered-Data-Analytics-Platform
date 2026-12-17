"""API integration tests for Phase 3 chat, history pagination, anomalies, and provider status."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.providers.base import LLMProviderError

SAMPLE_DIR = Path(__file__).resolve().parents[2] / "sample_data"


def _make_mock_client(tmp_path: Path) -> TestClient:
    settings = Settings(
        app_env="test",
        database_path=tmp_path / "chat_api.db",
        upload_dir=tmp_path / "uploads",
        llm_provider="mock",
        llm_allow_mock_provider=True,
        cors_origins=["http://localhost:5173"],
    )
    app = create_app(settings)
    return TestClient(app)


def test_provider_status_and_missing_credentials_error(client: TestClient) -> None:
    st_resp = client.get("/api/v1/providers/status")
    assert st_resp.status_code == 200
    st = st_resp.json()
    assert st["provider"] == "gemini"
    assert st["configured"] is False
    assert st["available"] is False
    assert st["privacy_mode"] == "cloud_metadata_only"

    sess = client.post("/api/v1/sessions").json()
    sid = sess["session_id"]
    chat_resp = client.post(
        f"/api/v1/sessions/{sid}/chat",
        headers={"X-Session-ID": sid, "X-Session-Token": sess["access_token"]},
        json={"question": "Which region generated the highest revenue?"},
    )
    assert chat_resp.status_code == 503
    assert chat_resp.json()["error"]["code"] == "LLM_PROVIDER_NOT_CONFIGURED"


def test_full_end_to_end_chat_anomalies_history_and_isolation(tmp_path: Path) -> None:
    gt = json.loads((SAMPLE_DIR / "eval_ground_truth.json").read_text(encoding="utf-8"))
    with _make_mock_client(tmp_path) as tc:
        st = tc.get("/api/v1/providers/status").json()
        assert st["configured"] is True
        assert st["available"] is True
        assert st["privacy_mode"] == "local"

        sess = tc.post("/api/v1/sessions").json()
        sid = sess["session_id"]
        hdrs = {"X-Session-ID": sid, "X-Session-Token": sess["access_token"]}

        files = [
            ("files", (name, (SAMPLE_DIR / name).read_bytes(), "text/csv"))
            for name in ("sales.csv", "customers.csv", "products.csv")
        ]
        up_resp = tc.post(f"/api/v1/sessions/{sid}/datasets", headers=hdrs, files=files)
        assert up_resp.status_code == 201
        by_tbl = {d["table_name"]: d["dataset_id"] for d in up_resp.json()["uploaded"]}

        # Confirm detected FK relationships
        rels = tc.get(f"/api/v1/sessions/{sid}/relationships", headers=hdrs).json()["relationships"]
        for r in rels:
            if r["left_column"] == r["right_column"] and r["cardinality"] != "many_to_many":
                tc.post(
                    f"/api/v1/sessions/{sid}/relationships",
                    headers=hdrs,
                    json={
                        "left_dataset_id": r["left_dataset_id"],
                        "left_column": r["left_column"],
                        "right_dataset_id": r["right_dataset_id"],
                        "right_column": r["right_column"],
                        "confirmed": True,
                    },
                )

        # Turn 1: EX-01 regional revenue
        r1 = tc.post(
            f"/api/v1/sessions/{sid}/chat",
            headers=hdrs,
            json={"question": "Which region generated the highest revenue?"},
        )
        assert r1.status_code == 200
        d1 = r1.json()
        assert d1["table_rows"][0]["region"] == "North"
        assert d1["table_rows"][0]["total_revenue"] == gt["ex_01_highest_revenue_region"]["top_revenue"]
        assert d1["charts"][0]["chart_type"] == "bar"

        # Turn 2: EX-05 SQL follow-up
        r2 = tc.post(
            f"/api/v1/sessions/{sid}/chat",
            headers=hdrs,
            json={"question": "Generate SQL for this analysis."},
        )
        assert r2.status_code == 200
        assert r2.json()["sql"] == d1["sql"]

        # Retrieve persisted analysis by ID
        run_resp = tc.get(
            f"/api/v1/sessions/{sid}/analysis/{d1['analysis_id']}",
            headers=hdrs,
        )
        assert run_resp.status_code == 200
        assert run_resp.json()["analysis_id"] == d1["analysis_id"]

        # Paginated conversation history (2 user + 2 assistant = 4 messages)
        p1 = tc.get(f"/api/v1/sessions/{sid}/messages?limit=2&offset=0", headers=hdrs).json()
        assert p1["total"] == 4
        assert len(p1["messages"]) == 2
        p2 = tc.get(f"/api/v1/sessions/{sid}/messages?limit=2&offset=2", headers=hdrs).json()
        assert len(p2["messages"]) == 2

        # Direct anomaly detection endpoint on sales
        anom_resp = tc.post(
            f"/api/v1/sessions/{sid}/anomalies/detect",
            headers=hdrs,
            json={"dataset_id": by_tbl["sales"], "method": "auto"},
        )
        assert anom_resp.status_code == 200
        anom_data = anom_resp.json()
        assert anom_data["total_rows_scanned"] == 158
        flagged = {f["record_id"] for f in anom_data["findings"] if f["record_id"]}
        assert {"ORD-1157", "ORD-1158"}.issubset(flagged)

        # Cross-session isolation checks
        sess2 = tc.post("/api/v1/sessions").json()
        sid2 = sess2["session_id"]
        hdrs2 = {"X-Session-ID": sid2, "X-Session-Token": sess2["access_token"]}

        cross_msgs = tc.get(f"/api/v1/sessions/{sid}/messages", headers=hdrs2)
        assert cross_msgs.status_code == 403
        assert cross_msgs.json()["error"]["code"] == "SESSION_ACCESS_DENIED"

        cross_run = tc.get(f"/api/v1/sessions/{sid2}/analysis/{d1['analysis_id']}", headers=hdrs2)
        assert cross_run.status_code == 404
        assert cross_run.json()["error"]["code"] == "ANALYSIS_NOT_FOUND"

        bad_cred = tc.post(
            f"/api/v1/sessions/{sid}/chat",
            headers={"X-Session-ID": "invalid!hdr"},
            json={"question": "test"},
        )
        assert bad_cred.status_code == 401


def test_chat_endpoint_propagates_sanitized_provider_failure(tmp_path: Path) -> None:
    from app.api.deps import get_llm_provider
    from app.providers.mock_provider import MockLLMProvider

    settings = Settings(
        app_env="test",
        database_path=tmp_path / "err_api.db",
        upload_dir=tmp_path / "uploads",
        llm_provider="mock",
        llm_allow_mock_provider=True,
    )
    app = create_app(settings)

    def _failing_provider():
        return MockLLMProvider(
            max_retries=0,
            scripted_structured=[
                LLMProviderError(
                    status_code=504,
                    code="LLM_TIMEOUT",
                    message="Provider request timed out.",
                    provider="mock",
                    retryable=False,
                )
            ],
        )

    app.dependency_overrides[get_llm_provider] = _failing_provider
    with TestClient(app) as tc:
        sess = tc.post("/api/v1/sessions").json()
        sid = sess["session_id"]
        hdrs = {"X-Session-ID": sid, "X-Session-Token": sess["access_token"]}
        tc.post(
            f"/api/v1/sessions/{sid}/datasets",
            headers=hdrs,
            files=[("files", ("sales.csv", (SAMPLE_DIR / "sales.csv").read_bytes(), "text/csv"))],
        )
        resp = tc.post(
            f"/api/v1/sessions/{sid}/chat",
            headers=hdrs,
            json={"question": "Which region generated the highest revenue?"},
        )
        assert resp.status_code == 504
        err = resp.json()["error"]
        assert err["code"] == "LLM_TIMEOUT"
        assert err["request_id"] == resp.headers["X-Request-ID"]
