"""Phase 6 tests for production hardening, mock-mode boundaries, concurrency, and eval harness."""

from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app

SAMPLE_DIR = Path(__file__).resolve().parents[2] / "sample_data"


def test_mock_mode_never_bypasses_session_token_or_sqlglot(tmp_path: Path) -> None:
    settings = Settings(
        app_env="test",
        database_path=tmp_path / "mock_sec.db",
        upload_dir=tmp_path / "uploads",
        llm_provider="mock",
        llm_allow_mock_provider=True,
        require_session_token=True,
    )
    app = create_app(settings)
    with TestClient(app) as tc:
        sess = tc.post("/api/v1/sessions").json()
        sid, tok = sess["session_id"], sess["access_token"]
        hdrs = {"X-Session-ID": sid, "X-Session-Token": tok}

        # Auth still enforced in mock mode
        unauth = tc.get(f"/api/v1/sessions/{sid}/datasets", headers={"X-Session-ID": sid})
        assert unauth.status_code == 401
        assert unauth.json()["error"]["code"] == "INVALID_SESSION_CREDENTIAL"

        up = tc.post(
            f"/api/v1/sessions/{sid}/datasets",
            headers=hdrs,
            files=[("files", ("sales.csv", (SAMPLE_DIR / "sales.csv").read_bytes(), "text/csv"))],
        )
        assert up.status_code == 201

        # SQLGlot still blocks unsafe SQL even when MockLLMProvider is enabled
        bad_sql = tc.post(
            f"/api/v1/sessions/{sid}/analysis/sql/execute",
            headers=hdrs,
            json={"sql": "DROP TABLE sales"},
        )
        assert bad_sql.status_code >= 400


def test_bounded_concurrency_sqlite_and_duckdb_smoke(tmp_path: Path) -> None:
    settings = Settings(
        app_env="test",
        database_path=tmp_path / "conc.db",
        upload_dir=tmp_path / "uploads",
        llm_provider="mock",
        llm_allow_mock_provider=True,
        require_session_token=True,
    )
    app = create_app(settings)
    with TestClient(app) as tc:
        sess = tc.post("/api/v1/sessions").json()
        sid, tok = sess["session_id"], sess["access_token"]
        hdrs = {"X-Session-ID": sid, "X-Session-Token": tok}
        up = tc.post(
            f"/api/v1/sessions/{sid}/datasets",
            headers=hdrs,
            files=[("files", ("sales.csv", (SAMPLE_DIR / "sales.csv").read_bytes(), "text/csv"))],
        )
        assert up.status_code == 201

        def _worker(idx: int) -> tuple[int, int]:
            if idx % 3 == 0:
                resp = tc.post(
                    f"/api/v1/sessions/{sid}/analysis/sql/execute",
                    headers=hdrs,
                    json={
                        "sql": "SELECT region, ROUND(SUM(revenue), 2) AS total_rev FROM sales GROUP BY region"
                    },
                )
            elif idx % 3 == 1:
                resp = tc.post(
                    f"/api/v1/sessions/{sid}/dashboards/generate",
                    headers=hdrs,
                    json={},
                )
            else:
                resp = tc.post(
                    f"/api/v1/sessions/{sid}/reports",
                    headers=hdrs,
                    json={"title": f"Conc {idx}", "format": "markdown"},
                )
            return resp.status_code, idx

        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(_worker, range(12)))

        assert all(code in (200, 201) for code, _ in results), results


def test_offline_standalone_evaluation_framework_passes_and_is_sanitized(tmp_path: Path) -> None:
    import sys

    repo_root = Path(__file__).resolve().parents[2]
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))
    import eval.run_eval as run_eval

    exit_code = run_eval.main(["--mode", "offline", "--output-dir", str(tmp_path), "--strict"])
    assert exit_code == 0

    json_files = list(tmp_path.glob("eval_offline_mock_*.json"))
    csv_files = list(tmp_path.glob("eval_offline_mock_*.csv"))
    md_files = list(tmp_path.glob("eval_offline_mock_*.md"))
    assert len(json_files) == 1
    assert len(csv_files) == 1
    assert len(md_files) == 1

    raw_json = json_files[0].read_text(encoding="utf-8")
    payload = json.loads(raw_json)
    assert payload["aggregate"]["total"] == 16
    assert payload["aggregate"]["passed"] == 16
    assert payload["aggregate"]["failed"] == 0
    assert not re.search(r"sec_[0-9a-f]{16,}|sess_[0-9a-f]{16,}", raw_json)
