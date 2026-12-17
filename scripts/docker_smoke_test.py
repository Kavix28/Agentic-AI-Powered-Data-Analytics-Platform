"""Reusable live HTTP end-to-end smoke test suite for DataLens AI (via Nginx / API proxy)."""

from __future__ import annotations

import argparse
import http.client
import json
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SAMPLE_SALES = PROJECT_ROOT / "sample_data" / "sales.csv"


def _http_call(
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    body: bytes | None = None,
    timeout: int = 30,
) -> tuple[int, dict[str, str], bytes]:
    req = urllib.request.Request(url, data=body, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            hdrs = {k.lower(): v for k, v in resp.headers.items()}
            return resp.status, hdrs, resp.read()
    except urllib.error.HTTPError as exc:
        hdrs = {k.lower(): v for k, v in exc.headers.items()}
        return exc.code, hdrs, exc.read()
    except (urllib.error.URLError, http.client.HTTPException) as exc:
        raise RuntimeError(f"HTTP connection error for {method} {url}: {exc}") from exc


def _json_call(
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    payload: Any = None,
    timeout: int = 60,
) -> tuple[int, dict[str, str], Any]:
    hdrs = dict(headers or {})
    data: bytes | None = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    code, resp_hdrs, raw = _http_call(method, url, headers=hdrs, body=data, timeout=timeout)
    parsed = json.loads(raw.decode("utf-8")) if raw else None
    return code, resp_hdrs, parsed


def _encode_multipart(field: str, filename: str, content: bytes) -> tuple[str, bytes]:
    boundary = f"----DataLensBoundary{uuid.uuid4().hex}"
    lines = [
        f"--{boundary}".encode("ascii"),
        f'Content-Disposition: form-data; name="{field}"; filename="{filename}"'.encode(),
        b"Content-Type: text/csv",
        b"",
        content,
        f"--{boundary}--".encode("ascii"),
        b"",
    ]
    return f"multipart/form-data; boundary={boundary}", b"\r\n".join(lines)


def _wait_for_ready(base: str, *, ready_timeout: int) -> None:
    """Poll Nginx /healthz and FastAPI /api/v1/ready with bounded backoff until healthy."""
    deadline = time.monotonic() + ready_timeout
    last_err = "readiness timeout"
    while time.monotonic() < deadline:
        try:
            code_h, _, _ = _http_call("GET", f"{base}/healthz", timeout=5)
            code_r, _, ready = _json_call("GET", f"{base}/api/v1/ready", timeout=5)
            if code_h == 200 and code_r == 200 and isinstance(ready, dict) and ready.get("sqlite_ok"):
                return
            last_err = f"healthz={code_h}, ready={code_r} {ready}"
        except Exception as exc:
            last_err = str(exc)
        time.sleep(1.5)
    raise RuntimeError(f"Timed out waiting for readiness at {base} after {ready_timeout}s: {last_err}")


def run_smoke_suite(*, base_url: str, expect_chat: bool, timeout: int, ready_timeout: int) -> None:
    base = base_url.rstrip("/")
    _wait_for_ready(base, ready_timeout=ready_timeout)

    # 1. Root SPA HTML & security headers
    code, hdrs, raw = _http_call("GET", f"{base}/", timeout=timeout)
    assert code == 200, f"GET / returned {code}"
    assert b"DataLens AI" in raw, "Landing HTML missing DataLens AI title"
    assert hdrs.get("x-content-type-options", "").lower() == "nosniff", f"Missing nosniff header: {hdrs}"

    # 2. SPA history fallback route
    code_spa, _, _ = _http_call("GET", f"{base}/datasets", timeout=timeout)
    assert code_spa == 200, f"SPA fallback /datasets returned {code_spa}"

    # 3. Health & readiness through reverse proxy
    code_h, _, health = _json_call("GET", f"{base}/api/v1/health", timeout=timeout)
    assert code_h == 200 and health["sqlite_ok"] is True, f"Unhealthy API response: {health}"

    code_r, _, ready = _json_call("GET", f"{base}/api/v1/ready", timeout=timeout)
    assert code_r == 200 and ready["upload_dir_writable"] is True, f"API not ready: {ready}"

    # 4. Provider status check
    code_p, _, prov = _json_call("GET", f"{base}/api/v1/providers/status", timeout=timeout)
    assert code_p == 200 and "provider" in prov, f"Provider status failed: {prov}"

    # 5. Create session & capture token
    code_s, _, sess = _json_call("POST", f"{base}/api/v1/sessions", timeout=timeout)
    assert code_s == 201, f"Session creation failed: {code_s} {sess}"
    sid = sess["session_id"]
    token = sess["access_token"]
    auth_hdrs = {"X-Session-ID": sid, "X-Session-Token": token}

    sid2 = ""
    hdrs2: dict[str, str] = {}
    try:
        # 6. Verify missing X-Session-Token is rejected cleanly
        code_unauth, _, _ = _json_call(
            "GET",
            f"{base}/api/v1/sessions/{sid}/datasets",
            headers={"X-Session-ID": sid},
            timeout=timeout,
        )
        assert code_unauth == 401, f"Expected 401 without token, got {code_unauth}"

        # 7. Upload CSV via reverse proxy
        ctype, mbody = _encode_multipart("files", "sales.csv", SAMPLE_SALES.read_bytes())
        code_up, _, raw_up = _http_call(
            "POST",
            f"{base}/api/v1/sessions/{sid}/datasets",
            headers={**auth_hdrs, "Content-Type": ctype},
            body=mbody,
            timeout=timeout,
        )
        up_json = json.loads(raw_up.decode("utf-8"))
        assert code_up == 201 and up_json["uploaded"][0]["row_count"] == 158, f"Upload failed: {up_json}"
        ds_id = up_json["uploaded"][0]["dataset_id"]

        # 8. Preview pagination
        code_prev, _, prev = _json_call(
            "GET",
            f"{base}/api/v1/sessions/{sid}/datasets/{ds_id}/preview?limit=10&offset=0",
            headers=auth_hdrs,
            timeout=timeout,
        )
        assert code_prev == 200 and len(prev["rows"]) == 10, f"Preview failed: {prev}"

        # 9. Quality & Anomaly detection
        code_q, _, qual = _json_call(
            "GET", f"{base}/api/v1/sessions/{sid}/quality", headers=auth_hdrs, timeout=timeout
        )
        assert code_q == 200 and qual["session_id"] == sid
        code_a, _, anom = _json_call(
            "POST",
            f"{base}/api/v1/sessions/{sid}/anomalies/detect",
            headers=auth_hdrs,
            payload={"dataset_id": ds_id, "method": "auto"},
            timeout=timeout,
        )
        assert code_a == 200 and any(f.get("record_id") == "ORD-1157" for f in anom["findings"])

        # 10. Automatic dashboard
        code_d, _, dash = _json_call(
            "POST",
            f"{base}/api/v1/sessions/{sid}/dashboards/generate",
            headers=auth_hdrs,
            payload={"dataset_ids": [ds_id]},
            timeout=timeout,
        )
        assert code_d == 201 and len(dash["widgets"]) >= 4

        # 11. SQL execute & warm cache hit
        sql = "SELECT region, ROUND(SUM(revenue), 2) AS total_rev FROM sales GROUP BY region"
        code_e1, _, e1 = _json_call(
            "POST",
            f"{base}/api/v1/sessions/{sid}/analysis/sql/execute",
            headers=auth_hdrs,
            payload={"sql": sql},
            timeout=timeout,
        )
        code_e2, _, e2 = _json_call(
            "POST",
            f"{base}/api/v1/sessions/{sid}/analysis/sql/execute",
            headers=auth_hdrs,
            payload={"sql": sql},
            timeout=timeout,
        )
        assert code_e1 == 200 and e1["cache_hit"] is False
        assert code_e2 == 200 and e2["cache_hit"] is True

        # 12. Unsafe SQL rejection
        code_vbad, _, vbad = _json_call(
            "POST",
            f"{base}/api/v1/sessions/{sid}/analysis/sql/validate",
            headers=auth_hdrs,
            payload={"sql": "DROP TABLE sales"},
            timeout=timeout,
        )
        assert code_vbad == 200 and vbad["valid"] is False

        # 13. Chat endpoint when provider is configured or --expect-chat
        if expect_chat or (prov.get("configured") and prov.get("available")):
            code_c, _, chat = _json_call(
                "POST",
                f"{base}/api/v1/sessions/{sid}/chat",
                headers=auth_hdrs,
                payload={"question": "Which region generated the highest revenue?"},
                timeout=max(timeout, 90),
            )
            assert code_c == 200, f"Chat failed: {code_c} {chat}"
            assert chat["table_rows"][0]["region"] == "North"

        # 14. Report PDF compile + reverse-proxy download
        code_rep, _, rep = _json_call(
            "POST",
            f"{base}/api/v1/sessions/{sid}/reports",
            headers=auth_hdrs,
            payload={"title": "Docker Smoke Report", "format": "pdf", "dataset_ids": [ds_id]},
            timeout=timeout,
        )
        assert code_rep == 201
        rep_id = rep["report_id"]
        code_dl, dl_hdrs, dl_bytes = _http_call(
            "GET",
            f"{base}/api/v1/sessions/{sid}/reports/{rep_id}/download",
            headers=auth_hdrs,
            timeout=timeout,
        )
        assert code_dl == 200 and dl_bytes.lstrip().startswith(b"%PDF-"), (
            "Downloaded PDF missing %PDF- header"
        )
        assert dl_hdrs.get("x-content-type-options", "").lower() == "nosniff"

        # 15. Cross-session isolation
        code_s2, _, sess2 = _json_call("POST", f"{base}/api/v1/sessions", timeout=timeout)
        assert code_s2 == 201
        sid2 = sess2["session_id"]
        hdrs2 = {"X-Session-ID": sid2, "X-Session-Token": sess2["access_token"]}
        code_cross, _, _ = _json_call(
            "GET", f"{base}/api/v1/sessions/{sid}/datasets", headers=hdrs2, timeout=timeout
        )
        assert code_cross == 403, f"Expected 403 cross-session deny, got {code_cross}"
    finally:
        # 16. Clean delete of smoke session(s)
        _http_call("DELETE", f"{base}/api/v1/sessions/{sid}", headers=auth_hdrs, timeout=timeout)
        if sid2 and hdrs2:
            _http_call("DELETE", f"{base}/api/v1/sessions/{sid2}", headers=hdrs2, timeout=timeout)


def main() -> int:
    parser = argparse.ArgumentParser(description="Live HTTP / Docker smoke test for DataLens AI")
    parser.add_argument("--base-url", default="http://127.0.0.1:3000")
    parser.add_argument("--expect-chat", action="store_true")
    parser.add_argument("--timeout", type=int, default=60)
    parser.add_argument("--ready-timeout", type=int, default=45)
    args = parser.parse_args()

    run_smoke_suite(
        base_url=args.base_url,
        expect_chat=args.expect_chat,
        timeout=args.timeout,
        ready_timeout=args.ready_timeout,
    )
    print(f"All 16 Docker/reverse-proxy smoke checks passed against {args.base_url}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
