"""Integration tests for health, readiness, session security, expiry, and error envelopes."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient

from app.api.deps import require_llm_configured
from app.core.config import Settings
from app.core.exceptions import AppError
from app.core.ids import generate_session_id
from app.main import create_app
from app.services.file_store import FileStore


def test_health_and_readiness_endpoints_without_llm_credentials(client: TestClient) -> None:
    resp = client.get("/api/v1/health", headers={"X-Request-ID": "req_custom_health"})
    assert resp.status_code == 200
    assert resp.headers["X-Request-ID"] == "req_custom_health"

    data = resp.json()
    assert data["status"] == "ok"
    assert data["app_name"] == "DataLens AI"
    assert data["sqlite_ok"] is True
    assert data["schema_version"] == 4
    assert data["llm_provider"] == "gemini"
    assert data["llm_configured"] is False
    assert data["llm_status_reason"] is not None

    ready = client.get("/api/v1/ready")
    assert ready.status_code == 200
    ready_data = ready.json()
    assert ready_data["status"] == "ready"
    assert ready_data["sqlite_ok"] is True
    assert ready_data["schema_version"] == 4
    assert ready_data["upload_dir_writable"] is True


def test_session_create_get_delete_lifecycle(client: TestClient) -> None:
    create_resp = client.post("/api/v1/sessions")
    assert create_resp.status_code == 201
    assert create_resp.headers.get("X-Request-ID", "").startswith("req_")
    created = create_resp.json()
    session_id = created["session_id"]
    token = created["access_token"]
    assert re.match(r"^sess_[0-9a-f]{32}$", session_id)
    assert re.match(r"^sec_[0-9a-f]{48}$", token)
    assert created["dataset_count"] == 0
    assert created["message_count"] == 0

    hdrs = {"X-Session-ID": session_id, "X-Session-Token": token}
    get_resp = client.get(
        f"/api/v1/sessions/{session_id}",
        headers=hdrs,
    )
    assert get_resp.status_code == 200
    assert get_resp.json()["session_id"] == session_id

    del_resp = client.delete(
        f"/api/v1/sessions/{session_id}",
        headers=hdrs,
    )
    assert del_resp.status_code == 204

    missing_resp = client.get(f"/api/v1/sessions/{session_id}")
    assert missing_resp.status_code == 404
    err = missing_resp.json()["error"]
    assert err["code"] == "SESSION_NOT_FOUND"
    assert err["request_id"] == missing_resp.headers["X-Request-ID"]


def test_invalid_session_credentials_are_rejected(client: TestClient) -> None:
    # Malformed path session ID (traversal / invalid characters)
    bad_path = client.get("/api/v1/sessions/sess_invalid_short")
    assert bad_path.status_code == 400
    assert bad_path.json()["error"]["code"] == "INVALID_SESSION_ID"

    valid = client.post("/api/v1/sessions").json()["session_id"]

    # Malformed X-Session-ID header
    bad_hdr = client.get(
        f"/api/v1/sessions/{valid}",
        headers={"X-Session-ID": "../etc/passwd"},
    )
    assert bad_hdr.status_code == 401
    assert bad_hdr.json()["error"]["code"] == "INVALID_SESSION_CREDENTIAL"


def test_cross_session_access_is_rejected(client: TestClient) -> None:
    ca = client.post("/api/v1/sessions").json()
    cb = client.post("/api/v1/sessions").json()
    session_a, tok_a = ca["session_id"], ca["access_token"]
    session_b, tok_b = cb["session_id"], cb["access_token"]

    get_cross = client.get(
        f"/api/v1/sessions/{session_b}",
        headers={"X-Session-ID": session_a, "X-Session-Token": tok_a},
    )
    assert get_cross.status_code == 403
    assert get_cross.json()["error"]["code"] == "SESSION_ACCESS_DENIED"

    del_cross = client.delete(
        f"/api/v1/sessions/{session_b}",
        headers={"X-Session-ID": session_a, "X-Session-Token": tok_a},
    )
    assert del_cross.status_code == 403
    assert del_cross.json()["error"]["code"] == "SESSION_ACCESS_DENIED"

    # Session B must still exist untouched
    verify_b = client.get(
        f"/api/v1/sessions/{session_b}",
        headers={"X-Session-ID": session_b, "X-Session-Token": tok_b},
    )
    assert verify_b.status_code == 200


def test_expired_session_is_rejected_and_cleaned_up(test_settings: Settings) -> None:
    app = create_app(test_settings)
    with TestClient(app) as client:
        created = client.post("/api/v1/sessions").json()
        session_id = created["session_id"]
        token = created["access_token"]
        session_dir = app.state.file_store.session_dir(session_id)
        session_dir.mkdir(parents=True, exist_ok=True)
        (session_dir / "temp.csv").write_text("a,b\n1,2\n", encoding="utf-8")

        with app.state.db.transaction() as conn:
            conn.execute(
                "UPDATE sessions SET expires_at = ? WHERE id = ?;",
                ("2000-01-01T00:00:00Z", session_id),
            )

        resp = client.get(
            f"/api/v1/sessions/{session_id}",
            headers={"X-Session-ID": session_id, "X-Session-Token": token},
        )
        assert resp.status_code == 404
        assert resp.json()["error"]["code"] == "SESSION_EXPIRED"
        assert not session_dir.exists()


def test_file_store_prevents_outside_directory_deletion(tmp_path: Path) -> None:
    upload_root = tmp_path / "uploads"
    outside_dir = tmp_path / "outside_secret"
    outside_dir.mkdir()
    secret_file = outside_dir / "keep.txt"
    secret_file.write_text("important", encoding="utf-8")

    store = FileStore(upload_root)
    valid_sid = generate_session_id()
    sess_dir = store.session_dir(valid_sid)
    sess_dir.mkdir()
    (sess_dir / "sample.csv").write_text("col\n1\n", encoding="utf-8")

    with pytest.raises(AppError):
        store.delete_session_files("../outside_secret")

    store.delete_session_files(valid_sid)
    assert not sess_dir.exists()
    assert secret_file.exists()


def test_require_llm_configured_returns_clear_503_error(test_settings: Settings) -> None:
    app = create_app(test_settings)

    @app.get("/api/v1/_test_llm_guard")
    def guarded_route(_: Settings = Depends(require_llm_configured)) -> dict[str, bool]:
        return {"ok": True}

    with TestClient(app) as client:
        resp = client.get("/api/v1/_test_llm_guard")
        assert resp.status_code == 503
        err = resp.json()["error"]
        assert err["code"] == "LLM_PROVIDER_NOT_CONFIGURED"
        assert err["details"]["provider"] == "gemini"
