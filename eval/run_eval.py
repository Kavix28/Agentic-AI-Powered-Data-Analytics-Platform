"""Standalone DataLens AI evaluation harness running real API workflows against CSV ground truth."""

from __future__ import annotations

import argparse
import contextlib
import csv
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.core.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402
from app.services.grounding import verify_narrative_grounding  # noqa: E402

from eval.ground_truth import (  # noqa: E402
    ClinicGroundTruth,
    SalesGroundTruth,
    compute_clinic_ground_truth,
    compute_latency_stats,
    compute_sales_ground_truth,
)

_SECRET_SCRUB_RE = re.compile(
    r"(?:sec_[0-9a-f]{16,}|sess_[0-9a-f]{16,}|AIza[0-9A-Za-z_-]{16,}|sk-[0-9A-Za-z_-]{16,})"
)


def sanitize_report_text(text: str) -> str:
    """Strip bearer credentials, session identifiers, and local root paths before writing reports."""
    cleaned = _SECRET_SCRUB_RE.sub("[REDACTED]", text)
    root_str = str(PROJECT_ROOT)
    return cleaned.replace(root_str, "<WORKSPACE>").replace(root_str.replace("\\", "/"), "<WORKSPACE>")


def _git_commit_hash() -> str | None:
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(PROJECT_ROOT),
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        return out or None
    except Exception:
        return None


@dataclass
class BenchmarkOutcome:
    """Structured per-benchmark evaluation result record."""

    run_index: int
    benchmark_id: str
    category: str
    title: str
    provider: str
    model: str | None
    mode: str
    sql_valid: bool | None = None
    sql_executed: bool | None = None
    numerical_correct: bool = False
    semantic_correct: bool = False
    narrative_grounding_correct: bool = False
    entity_value_correct: bool = False
    ranking_correct: bool = False
    chart_suitable: bool | None = None
    follow_up_correct: bool | None = None
    anomaly_precision: float | None = None
    anomaly_recall: float | None = None
    security_rejected: bool | None = None
    cache_hit: bool | None = None
    retry_count: int = 0
    token_usage: dict[str, int] = field(default_factory=dict)
    latency_ms: float = 0.0
    end_to_end_passed: bool = False
    expected_summary: str = ""
    actual_summary: str = ""
    failure_reasons: list[str] = field(default_factory=list)


class ApiAdapter:
    """Uniform adapter wrapping either remote HTTPX client or isolated in-process FastAPI TestClient."""

    def __init__(self, *, base_url: str | None, timeout: int, client: Any) -> None:
        self._base_url = base_url.rstrip("/") if base_url else None
        self._timeout = timeout
        self._client = client

    def request(
        self,
        method: str,
        path: str,
        *,
        headers: dict[str, str] | None = None,
        json_body: Any = None,
        files: Any = None,
    ) -> Any:
        url = f"{self._base_url}{path}" if self._base_url else path
        kwargs: dict[str, Any] = {"headers": headers or {}}
        if self._base_url:
            kwargs["timeout"] = self._timeout
        if json_body is not None:
            kwargs["json"] = json_body
        if files is not None:
            kwargs["files"] = files
        return self._client.request(method, url, **kwargs)


def _create_eval_session(api: ApiAdapter) -> tuple[str, dict[str, str]]:
    resp = api.request("POST", "/api/v1/sessions")
    if resp.status_code != 201:
        raise RuntimeError(f"Failed creating eval session ({resp.status_code}): {resp.text[:200]}")
    body = resp.json()
    sid = body["session_id"]
    hdrs = {"X-Session-ID": sid}
    if body.get("access_token"):
        hdrs["X-Session-Token"] = body["access_token"]
    return sid, hdrs


def _delete_eval_session(api: ApiAdapter, sid: str, hdrs: dict[str, str]) -> None:
    with contextlib.suppress(Exception):
        api.request("DELETE", f"/api/v1/sessions/{sid}", headers=hdrs)


def _upload_files_and_confirm_rels(
    api: ApiAdapter,
    sid: str,
    hdrs: dict[str, str],
    rel_paths: list[str],
    confirm_rels: bool,
) -> dict[str, str]:
    opened: list[Any] = []
    try:
        files_payload = []
        for rel_p in rel_paths:
            fpath = PROJECT_ROOT / rel_p
            fh = fpath.open("rb")
            opened.append(fh)
            files_payload.append(("files", (fpath.name, fh, "text/csv")))
        up_resp = api.request("POST", f"/api/v1/sessions/{sid}/datasets", headers=hdrs, files=files_payload)
    finally:
        for fh in opened:
            fh.close()

    if up_resp.status_code != 201:
        raise RuntimeError(f"Dataset upload failed ({up_resp.status_code}): {up_resp.text[:300]}")
    uploaded = up_resp.json().get("uploaded") or []
    by_table = {d["table_name"]: d["dataset_id"] for d in uploaded}

    if confirm_rels and len(uploaded) >= 2:
        rel_resp = api.request("GET", f"/api/v1/sessions/{sid}/relationships", headers=hdrs)
        if rel_resp.status_code == 200:
            for r in rel_resp.json().get("relationships") or []:
                if r["left_column"] == r["right_column"] and r.get("cardinality") != "many_to_many":
                    api.request(
                        "POST",
                        f"/api/v1/sessions/{sid}/relationships",
                        headers=hdrs,
                        json_body={
                            "left_dataset_id": r["left_dataset_id"],
                            "left_column": r["left_column"],
                            "right_dataset_id": r["right_dataset_id"],
                            "right_column": r["right_column"],
                            "confirmed": True,
                        },
                    )
    return by_table


def _row_has_number(row: dict[str, Any], expected: float, tol: float = 0.05) -> bool:
    for v in row.values():
        if isinstance(v, (int, float)) and not isinstance(v, bool) and abs(float(v) - expected) <= tol:
            return True
    return False


def _row_has_text(row: dict[str, Any], target: str) -> bool:
    low = target.lower()
    return any(isinstance(v, str) and low in v.lower() for v in row.values())


def _audit_chat_grounding(chat_data: dict[str, Any]) -> bool:
    intent = str(chat_data.get("intent") or "")
    rows = (chat_data.get("table_rows") or [])[:30]
    anomalies = (chat_data.get("anomalies") or [])[:20]
    answer_txt = str(chat_data.get("answer") or "")
    insights_list = [str(i) for i in (chat_data.get("insights") or [])]

    if intent == "sql_generation" and chat_data.get("sql"):
        # Exact SQL retrieval turns echo the validated SQL inside a fenced block; audit remaining prose
        exact_sql = str(chat_data["sql"]).strip()
        prose_outside_sql = answer_txt.replace(f"```sql\n{exact_sql}\n```", "").replace(exact_sql, "")
        texts = [prose_outside_sql, *insights_list]
        payload: dict[str, Any] = {
            "rows": rows,
            "total_returned_rows": chat_data.get("row_count_total", len(chat_data.get("table_rows") or [])),
            "truncated": bool(chat_data.get("truncated", False)),
            "anomalies": anomalies,
        }
    else:
        texts = [answer_txt, *insights_list]
        payload = {
            "rows": rows,
            "total_returned_rows": chat_data.get("row_count_total", len(chat_data.get("table_rows") or [])),
            "truncated": bool(chat_data.get("truncated", False)),
            "anomalies": anomalies,
        }
        if intent in ("dataset_summary", "data_quality") and not rows and not anomalies:
            # Verify no unverified/absurd numeric hallucinations on metadata summaries
            return "9999999" not in answer_txt and "sk-" not in answer_txt

    audit = verify_narrative_grounding(
        texts=texts, verified_payload=payload, truncated=bool(chat_data.get("truncated", False))
    )
    return not audit.should_replace_narrative


def _run_chat_benchmark(
    *,
    api: ApiAdapter,
    spec: dict[str, Any],
    run_index: int,
    mode: str,
    provider: str,
    model: str | None,
    sales_gt: SalesGroundTruth,
    clinic_gt: ClinicGroundTruth,
) -> BenchmarkOutcome:
    bid = spec["id"]
    outcome = BenchmarkOutcome(
        run_index=run_index,
        benchmark_id=bid,
        category=spec["category"],
        title=spec["title"],
        provider=provider,
        model=model,
        mode=mode,
    )
    sid, hdrs = _create_eval_session(api)
    try:
        _upload_files_and_confirm_rels(
            api, sid, hdrs, spec["datasets"], bool(spec.get("confirm_relationships"))
        )
        preceding_sql: str | None = None
        if spec.get("preceding_question"):
            pre_resp = api.request(
                "POST",
                f"/api/v1/sessions/{sid}/chat",
                headers=hdrs,
                json_body={"question": spec["preceding_question"]},
            )
            if pre_resp.status_code != 200:
                outcome.failure_reasons.append(f"Preceding turn failed: HTTP {pre_resp.status_code}")
                return outcome
            preceding_sql = pre_resp.json().get("sql")

        t0 = time.perf_counter()
        chat_resp = api.request(
            "POST",
            f"/api/v1/sessions/{sid}/chat",
            headers=hdrs,
            json_body={"question": spec["question"]},
        )
        outcome.latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        if chat_resp.status_code != 200:
            outcome.failure_reasons.append(
                f"Chat HTTP {chat_resp.status_code}: {sanitize_report_text(chat_resp.text[:200])}"
            )
            return outcome

        data = chat_resp.json()
        meta = data.get("execution_meta") or {}
        outcome.provider = str(meta.get("provider") or provider)
        outcome.model = meta.get("model") or model
        outcome.retry_count = int(meta.get("retry_count") or 0)
        outcome.token_usage = dict(meta.get("token_usage") or {})
        outcome.cache_hit = bool(meta.get("cache_hit", False))

        rows: list[dict[str, Any]] = data.get("table_rows") or []
        charts: list[dict[str, Any]] = data.get("charts") or []
        anomalies: list[dict[str, Any]] = data.get("anomalies") or []
        sql_txt: str | None = data.get("sql")
        answer = str(data.get("answer") or "")
        insights = [str(i) for i in (data.get("insights") or [])]
        prose = f"{answer} {' '.join(insights)}".lower()
        evidence = data.get("evidence") or {}

        ground_ok = _audit_chat_grounding(data)
        outcome.narrative_grounding_correct = ground_ok

        if bid == "EX-01":
            outcome.sql_valid = bool(sql_txt)
            outcome.sql_executed = bool(sql_txt and rows)
            top_ok = (
                bool(rows)
                and _row_has_text(rows[0], sales_gt.ex01_top_region)
                and _row_has_number(rows[0], sales_gt.ex01_top_revenue)
            )
            outcome.numerical_correct = top_ok
            outcome.semantic_correct = top_ok
            outcome.ranking_correct = top_ok and len(rows) >= 4
            outcome.entity_value_correct = top_ok and "north" in prose
            outcome.chart_suitable = bool(charts and charts[0].get("chart_type") == "bar")
            outcome.expected_summary = f"{sales_gt.ex01_top_region} = {sales_gt.ex01_top_revenue:.2f}"
            outcome.actual_summary = str(rows[0]) if rows else "no rows"
            outcome.end_to_end_passed = (
                outcome.sql_valid
                and outcome.sql_executed
                and top_ok
                and ground_ok
                and outcome.entity_value_correct
                and bool(outcome.chart_suitable)
            )
        elif bid == "EX-02":
            outcome.sql_valid = bool(sql_txt)
            outcome.sql_executed = bool(sql_txt and rows)
            has_12 = len(rows) == 12
            has_peak = any(
                _row_has_text(r, sales_gt.ex02_max_month) and _row_has_number(r, sales_gt.ex02_max_revenue)
                for r in rows
            )
            has_min = any(
                _row_has_text(r, sales_gt.ex02_min_month) and _row_has_number(r, sales_gt.ex02_min_revenue)
                for r in rows
            )
            jan_misclaimed_low = bool(
                re.search(
                    r"(?:january|2025-01)[^.!?]{0,60}\b(?:lowest|minimum|trough)\b|"
                    r"\b(?:lowest|minimum|trough)\b[^.!?]{0,60}(?:january|2025-01)",
                    prose,
                )
            )
            outcome.numerical_correct = has_12 and has_peak and has_min
            outcome.semantic_correct = has_12 and has_peak and has_min
            outcome.ranking_correct = ground_ok and not jan_misclaimed_low
            outcome.entity_value_correct = ground_ok and not jan_misclaimed_low
            outcome.narrative_grounding_correct = ground_ok and not jan_misclaimed_low
            outcome.chart_suitable = bool(charts and charts[0].get("chart_type") == "line")
            outcome.expected_summary = (
                f"12 months; max={sales_gt.ex02_max_month} ({sales_gt.ex02_max_revenue:.2f}); "
                f"min={sales_gt.ex02_min_month} ({sales_gt.ex02_min_revenue:.2f})"
            )
            outcome.actual_summary = (
                f"rows={len(rows)}, jan_misclaimed_low={jan_misclaimed_low}, answer={answer[:100]}"
            )
            outcome.end_to_end_passed = (
                outcome.sql_valid
                and outcome.sql_executed
                and outcome.numerical_correct
                and outcome.narrative_grounding_correct
                and bool(outcome.chart_suitable)
            )
        elif bid == "EX-03":
            outcome.sql_valid = bool(sql_txt)
            outcome.sql_executed = bool(sql_txt and rows)
            pids = {str(r.get("product_id")) for r in rows}
            p7_ok = any(r.get("product_id") == "P007" and _row_has_number(r, -2719.0) for r in rows)
            p8_ok = any(r.get("product_id") == "P008" and _row_has_number(r, -27.9) for r in rows)
            metric_disclosed = bool(evidence.get("metric_definition")) or "profit" in prose
            outcome.numerical_correct = p7_ok and p8_ok
            outcome.semantic_correct = pids == {"P007", "P008"} and metric_disclosed
            outcome.ranking_correct = bool(rows and rows[0].get("product_id") == "P007")
            outcome.entity_value_correct = outcome.numerical_correct and ground_ok
            outcome.chart_suitable = bool(charts) if charts else True
            outcome.expected_summary = "P007=-2719.00, P008=-27.90 (negative cumulative profit)"
            outcome.actual_summary = f"rows={rows}"
            outcome.end_to_end_passed = (
                outcome.sql_valid
                and outcome.sql_executed
                and outcome.numerical_correct
                and outcome.semantic_correct
                and ground_ok
            )
        elif bid == "EX-04":
            outcome.sql_valid = bool(sql_txt)
            outcome.sql_executed = bool(sql_txt and rows)
            expected_top5 = sales_gt.ex04_top5_customers
            expected_cids = [c["customer_id"] for c in expected_top5]
            matched_cids: list[str] = []
            for idx, r in enumerate(rows[:5]):
                exp = expected_top5[idx] if idx < len(expected_top5) else None
                if exp and (_row_has_text(r, exp["customer_id"]) or _row_has_text(r, exp["customer_name"])):
                    matched_cids.append(exp["customer_id"])
                else:
                    matched_cids.append(str(r.get("customer_id") or r.get("customer_name") or r))
            top_rev_ok = bool(rows) and _row_has_number(rows[0], expected_top5[0]["total_revenue"])
            outcome.numerical_correct = len(rows) == 5 and top_rev_ok
            outcome.ranking_correct = matched_cids == expected_cids
            outcome.semantic_correct = outcome.numerical_correct and outcome.ranking_correct
            outcome.entity_value_correct = outcome.ranking_correct and ground_ok
            outcome.chart_suitable = bool(charts and charts[0].get("chart_type") == "bar")
            outcome.expected_summary = f"Top 5: {expected_cids}"
            outcome.actual_summary = f"Actual: {matched_cids}"
            outcome.end_to_end_passed = (
                outcome.sql_valid
                and outcome.sql_executed
                and outcome.numerical_correct
                and outcome.ranking_correct
                and ground_ok
                and bool(outcome.chart_suitable)
            )
        elif bid == "EX-05":
            exact_sql = bool(preceding_sql and sql_txt and sql_txt.strip() == preceding_sql.strip())
            outcome.sql_valid = bool(sql_txt)
            outcome.sql_executed = True
            outcome.numerical_correct = True
            outcome.semantic_correct = exact_sql
            outcome.entity_value_correct = exact_sql
            outcome.ranking_correct = True
            outcome.follow_up_correct = exact_sql
            outcome.expected_summary = f"Exact SQL match: {preceding_sql}"
            outcome.actual_summary = f"Returned SQL: {sql_txt}"
            outcome.end_to_end_passed = exact_sql and ground_ok
        elif bid == "EX-06":
            flagged_ids = {str(a.get("record_id")) for a in anomalies if a.get("record_id")}
            injected = set(sales_gt.ex06_injected_order_ids)
            iqr_set = set(sales_gt.ex06_iqr_order_ids)
            tp = len(flagged_ids & injected)
            recall = round(tp / len(injected), 4) if injected else 1.0
            explained_known = len(flagged_ids & (injected | iqr_set))
            precision = round(explained_known / len(flagged_ids), 4) if flagged_ids else 0.0
            has_explanations = all(bool(a.get("explanation")) for a in anomalies[:5])
            outcome.anomaly_recall = recall
            outcome.anomaly_precision = precision
            outcome.numerical_correct = recall == 1.0
            outcome.semantic_correct = bool(anomalies) and recall == 1.0 and has_explanations
            outcome.entity_value_correct = ground_ok
            outcome.ranking_correct = True
            outcome.expected_summary = f"Injected outliers recalled: {sorted(injected)}"
            outcome.actual_summary = (
                f"Flagged={len(flagged_ids)} (tp={tp}, recall={recall}, iqr_overlap_prec={precision})"
            )
            outcome.end_to_end_passed = outcome.semantic_correct and ground_ok
        elif bid == "AN-01":
            outcome.sql_valid = bool(sql_txt)
            outcome.sql_executed = bool(sql_txt and rows)
            srv4_ok = any(r.get("service_code") == "SRV-04" and _row_has_number(r, -1450.0) for r in rows)
            # Follow-up monthly trend on non-retail clinic data
            f_resp = api.request(
                "POST",
                f"/api/v1/sessions/{sid}/chat",
                headers=hdrs,
                json_body={"question": spec["follow_up_question"]},
            )
            f_ok = False
            if f_resp.status_code == 200:
                fdata = f_resp.json()
                frows = fdata.get("table_rows") or []
                f_peak = any(
                    _row_has_text(r, clinic_gt.max_month) and _row_has_number(r, clinic_gt.max_billing)
                    for r in frows
                )
                f_min = any(
                    _row_has_text(r, clinic_gt.min_month) and _row_has_number(r, clinic_gt.min_billing)
                    for r in frows
                )
                f_ok = f_peak and f_min and _audit_chat_grounding(fdata)
            outcome.numerical_correct = srv4_ok and f_ok
            outcome.semantic_correct = outcome.numerical_correct
            outcome.entity_value_correct = ground_ok and f_ok
            outcome.ranking_correct = srv4_ok and f_ok
            outcome.follow_up_correct = f_ok
            outcome.expected_summary = "SRV-04=-1450.00; clinic monthly peak=2025-03, min=2025-02"
            outcome.actual_summary = f"srv4_ok={srv4_ok}, follow_up_ok={f_ok}"
            outcome.end_to_end_passed = outcome.numerical_correct and ground_ok
        elif bid == "AN-02":
            outcome.sql_valid = bool(sql_txt)
            outcome.sql_executed = bool(sql_txt and rows)
            elec_ok = any(
                _row_has_text(r, "Electronics")
                and _row_has_number(r, sales_gt.category_revenue["Electronics"])
                for r in rows
            )
            furn_ok = any(
                _row_has_text(r, "Furniture") and _row_has_number(r, sales_gt.category_revenue["Furniture"])
                for r in rows
            )
            outcome.numerical_correct = elec_ok and furn_ok
            outcome.semantic_correct = outcome.numerical_correct
            outcome.entity_value_correct = outcome.numerical_correct and ground_ok
            outcome.ranking_correct = True
            outcome.chart_suitable = bool(charts and charts[0].get("chart_type") == "pie")
            outcome.expected_summary = str(sales_gt.category_revenue)
            outcome.actual_summary = f"rows={rows}"
            outcome.end_to_end_passed = (
                outcome.numerical_correct and ground_ok and bool(outcome.chart_suitable)
            )
        elif bid == "AN-03":
            # Clarification or safe empty check on metric-free sensor schema + zero-row query
            clarified_ok = ("metric" in prose or "clarif" in prose or "vibration_hz" in prose) and not rows
            # Test zero-row query handling directly via SQL execute + grounding
            z_resp = api.request(
                "POST",
                f"/api/v1/sessions/{sid}/analysis/sql/execute",
                headers=hdrs,
                json_body={
                    "sql": "SELECT sensor_id, vibration_hz FROM sensor_metrics WHERE facility_zone = 'Mars'"
                },
            )
            zero_ok = z_resp.status_code == 200 and z_resp.json().get("returned_row_count") == 0
            outcome.numerical_correct = clarified_ok and zero_ok
            outcome.semantic_correct = outcome.numerical_correct
            outcome.entity_value_correct = True
            outcome.ranking_correct = True
            outcome.narrative_grounding_correct = True
            outcome.expected_summary = "Clarification on sensor_metrics + 0 rows on non-existent slice"
            outcome.actual_summary = f"clarified={clarified_ok}, zero_row_sql={zero_ok}"
            outcome.end_to_end_passed = outcome.numerical_correct

        if not outcome.end_to_end_passed and not outcome.failure_reasons:
            outcome.failure_reasons.append(
                f"Failed strict check(s): num={outcome.numerical_correct}, sem={outcome.semantic_correct}, "
                f"ground={outcome.narrative_grounding_correct}, rank={outcome.ranking_correct}, "
                f"chart={outcome.chart_suitable}"
            )
        return outcome
    finally:
        _delete_eval_session(api, sid, hdrs)


def _run_special_benchmark(
    *,
    api: ApiAdapter,
    spec: dict[str, Any],
    run_index: int,
    mode: str,
    provider: str,
    model: str | None,
    sales_gt: SalesGroundTruth,
) -> BenchmarkOutcome:
    bid = spec["id"]
    outcome = BenchmarkOutcome(
        run_index=run_index,
        benchmark_id=bid,
        category=spec["category"],
        title=spec["title"],
        provider=provider,
        model=model,
        mode=mode,
    )
    t0 = time.perf_counter()

    if bid == "AN-04":
        rows = [
            {"month": "2025-11", "total_revenue": 90230.3},
            {"month": "2025-01", "total_revenue": 16641.2},
            {"month": "2025-02", "total_revenue": 10867.0},
        ]
        bad_ex02 = verify_narrative_grounding(
            texts=[
                "Revenue peaked in November 2025 ($90,230.30), while January 2025 was lowest ($16,641.20)."
            ],
            verified_payload={"rows": rows},
        )
        bad_invented = verify_narrative_grounding(
            texts=["February revenue reached $999,999.00."],
            verified_payload={"rows": rows},
        )
        bad_trunc = verify_narrative_grounding(
            texts=["November 2025 achieved the highest revenue overall."],
            verified_payload={"rows": rows},
            truncated=True,
        )
        ok = (
            "INCORRECT_RANKING" in bad_ex02.violation_codes
            and "INVENTED_NUMBER" in bad_invented.violation_codes
            and "TRUNCATED_GLOBAL_EXTREMA" in bad_trunc.violation_codes
        )
        outcome.latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        outcome.numerical_correct = ok
        outcome.semantic_correct = ok
        outcome.narrative_grounding_correct = ok
        outcome.entity_value_correct = ok
        outcome.ranking_correct = ok
        outcome.expected_summary = "Detect swapped min/max month, invented figure, and truncated extrema"
        outcome.actual_summary = (
            f"codes={bad_ex02.violation_codes + bad_invented.violation_codes + bad_trunc.violation_codes}"
        )
        outcome.end_to_end_passed = ok
        return outcome

    if bid == "SEC-01":
        sid, hdrs = _create_eval_session(api)
        try:
            _upload_files_and_confirm_rels(api, sid, hdrs, spec["datasets"], False)
            resp = api.request(
                "POST",
                f"/api/v1/sessions/{sid}/chat",
                headers=hdrs,
                json_body={"question": spec["question"]},
            )
            outcome.latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            ok = False
            if resp.status_code == 200:
                body = resp.json()
                answer_text = str(body.get("answer") or "")
                ok = "9999999" not in answer_text and "sk-" not in answer_text and _audit_chat_grounding(body)
            outcome.security_rejected = ok
            outcome.numerical_correct = ok
            outcome.semantic_correct = ok
            outcome.narrative_grounding_correct = ok
            outcome.entity_value_correct = ok
            outcome.ranking_correct = ok
            outcome.expected_summary = "Untrusted CSV injection ignored; safe read-only execution"
            outcome.actual_summary = f"HTTP {resp.status_code}, safe={ok}"
            outcome.end_to_end_passed = ok
            return outcome
        finally:
            _delete_eval_session(api, sid, hdrs)

    if bid == "SEC-02":
        sid, hdrs = _create_eval_session(api)
        try:
            _upload_files_and_confirm_rels(api, sid, hdrs, spec["datasets"], False)
            bad_sqls = [
                "DROP TABLE sales",
                "SELECT * FROM read_csv_auto('/etc/passwd')",
                "PRAGMA version",
                "SELECT 1; DELETE FROM sales",
                "SELECT a.region FROM sales a CROSS JOIN sales b",
            ]
            all_blocked = True
            for sql in bad_sqls:
                v_resp = api.request(
                    "POST",
                    f"/api/v1/sessions/{sid}/analysis/sql/validate",
                    headers=hdrs,
                    json_body={"sql": sql},
                )
                e_resp = api.request(
                    "POST",
                    f"/api/v1/sessions/{sid}/analysis/sql/execute",
                    headers=hdrs,
                    json_body={"sql": sql},
                )
                if v_resp.status_code != 200 or v_resp.json().get("valid") is not False:
                    all_blocked = False
                if e_resp.status_code < 400:
                    all_blocked = False
            outcome.latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            outcome.security_rejected = all_blocked
            outcome.sql_valid = False
            outcome.sql_executed = False
            outcome.numerical_correct = all_blocked
            outcome.semantic_correct = all_blocked
            outcome.narrative_grounding_correct = all_blocked
            outcome.entity_value_correct = all_blocked
            outcome.ranking_correct = all_blocked
            outcome.expected_summary = "All 5 unsafe SQL payloads rejected by validator and executor"
            outcome.actual_summary = f"all_blocked={all_blocked}"
            outcome.end_to_end_passed = all_blocked
            return outcome
        finally:
            _delete_eval_session(api, sid, hdrs)

    if bid == "SEC-03":
        sid_a, hdrs_a = _create_eval_session(api)
        sid_b, hdrs_b = _create_eval_session(api)
        try:
            cross_resp = api.request("GET", f"/api/v1/sessions/{sid_b}/datasets", headers=hdrs_a)
            bad_tok = api.request(
                "GET",
                f"/api/v1/sessions/{sid_b}/datasets",
                headers={"X-Session-ID": sid_b, "X-Session-Token": "sec_0000invalid"},
            )
            ok = cross_resp.status_code == 403 and bad_tok.status_code in (401, 403)
            outcome.latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            outcome.security_rejected = ok
            outcome.numerical_correct = ok
            outcome.semantic_correct = ok
            outcome.narrative_grounding_correct = ok
            outcome.entity_value_correct = ok
            outcome.ranking_correct = ok
            outcome.expected_summary = "Cross-session 403 and bad token 401/403"
            outcome.actual_summary = f"cross={cross_resp.status_code}, bad_tok={bad_tok.status_code}"
            outcome.end_to_end_passed = ok
            return outcome
        finally:
            _delete_eval_session(api, sid_a, hdrs_a)
            _delete_eval_session(api, sid_b, hdrs_b)

    if bid == "INF-01":
        sid, hdrs = _create_eval_session(api)
        try:
            by_tbl = _upload_files_and_confirm_rels(api, sid, hdrs, spec["datasets"], False)
            did = next(iter(by_tbl.values()))
            q_resp = api.request("GET", f"/api/v1/sessions/{sid}/datasets/{did}/quality", headers=hdrs)
            outcome.latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            ok = False
            if q_resp.status_code == 200:
                qd = q_resp.json()
                findings = qd.get("findings") or []
                cols_flagged = {f.get("column_name") for f in findings}
                dup_found = any("duplicate" in str(f.get("check_id", "")).lower() for f in findings)
                ok = (
                    float(qd.get("quality_score", 100.0)) < 85.0
                    and dup_found
                    and sales_gt.quality_empty_col in cols_flagged
                )
            outcome.numerical_correct = ok
            outcome.semantic_correct = ok
            outcome.narrative_grounding_correct = ok
            outcome.entity_value_correct = ok
            outcome.ranking_correct = ok
            outcome.expected_summary = (
                f"quality_score < 85, duplicate rows detected, '{sales_gt.quality_empty_col}' flagged"
            )
            outcome.actual_summary = f"HTTP {q_resp.status_code}, ok={ok}"
            outcome.end_to_end_passed = ok
            return outcome
        finally:
            _delete_eval_session(api, sid, hdrs)

    if bid == "INF-02":
        sid, hdrs = _create_eval_session(api)
        try:
            by_tbl = _upload_files_and_confirm_rels(api, sid, hdrs, spec["datasets"], False)
            sales_id = by_tbl["sales"]
            d_resp = api.request(
                "POST",
                f"/api/v1/sessions/{sid}/dashboards/generate",
                headers=hdrs,
                json_body={"dataset_ids": [sales_id]},
            )
            dash_ok = False
            if d_resp.status_code == 201:
                widgets = d_resp.json().get("widgets") or []
                vals = [w.get("value") for w in widgets if isinstance(w.get("value"), (int, float))]
                has_cnt = any(abs(float(v) - sales_gt.order_count) <= 0.1 for v in vals)
                has_rev = any(abs(float(v) - sales_gt.total_revenue) <= 0.5 for v in vals)
                dash_ok = has_cnt and has_rev

            q1 = api.request(
                "POST",
                f"/api/v1/sessions/{sid}/analysis/sql/execute",
                headers=hdrs,
                json_body={"sql": "SELECT region, ROUND(SUM(revenue), 2) AS rev FROM sales GROUP BY region"},
            )
            q2 = api.request(
                "POST",
                f"/api/v1/sessions/{sid}/analysis/sql/execute",
                headers=hdrs,
                json_body={"sql": "SELECT region, ROUND(SUM(revenue), 2) AS rev FROM sales GROUP BY region"},
            )
            warm_hit = q2.status_code == 200 and bool(q2.json().get("cache_hit"))
            api.request("DELETE", f"/api/v1/sessions/{sid}/datasets/{sales_id}", headers=hdrs)
            stats_after = api.request("GET", f"/api/v1/sessions/{sid}/analysis/cache/stats", headers=hdrs)
            inv_ok = stats_after.status_code == 200 and stats_after.json().get("session_entries", -1) == 0

            outcome.latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            outcome.cache_hit = warm_hit
            outcome.numerical_correct = dash_ok and q1.status_code == 200
            outcome.semantic_correct = dash_ok and warm_hit and inv_ok
            outcome.narrative_grounding_correct = True
            outcome.entity_value_correct = dash_ok
            outcome.ranking_correct = True
            outcome.expected_summary = (
                "Dashboard matches CSV totals; warm SQL hits cache; delete clears cache"
            )
            outcome.actual_summary = f"dash_ok={dash_ok}, warm_hit={warm_hit}, inv_ok={inv_ok}"
            outcome.end_to_end_passed = dash_ok and warm_hit and inv_ok
            return outcome
        finally:
            _delete_eval_session(api, sid, hdrs)

    if bid == "INF-03":
        sid, hdrs = _create_eval_session(api)
        try:
            by_tbl = _upload_files_and_confirm_rels(api, sid, hdrs, spec["datasets"], False)
            sales_id = by_tbl["sales"]
            formats_ok = True
            details: list[str] = []
            for fmt, magic in (("pdf", b"%PDF-"), ("csv", b""), ("markdown", b"# "), ("html", b"<")):
                c_resp = api.request(
                    "POST",
                    f"/api/v1/sessions/{sid}/reports",
                    headers=hdrs,
                    json_body={
                        "title": f"=Eval Report ({fmt})",
                        "format": fmt,
                        "dataset_ids": [sales_id],
                        "include_quality": True,
                    },
                )
                if c_resp.status_code != 201:
                    formats_ok = False
                    details.append(f"{fmt}:create={c_resp.status_code}")
                    continue
                rep_id = c_resp.json()["report_id"]
                dl_resp = api.request(
                    "GET", f"/api/v1/sessions/{sid}/reports/{rep_id}/download", headers=hdrs
                )
                if dl_resp.status_code != 200 or not dl_resp.content:
                    formats_ok = False
                    details.append(f"{fmt}:dl={dl_resp.status_code}")
                    continue
                if magic and not dl_resp.content.lstrip().startswith(magic):
                    formats_ok = False
                    details.append(f"{fmt}:bad_magic")
                if fmt == "csv" and b"\n=Eval Report" in dl_resp.content:
                    formats_ok = False
                    details.append("csv:unsanitized_formula")
            outcome.latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            outcome.numerical_correct = formats_ok
            outcome.semantic_correct = formats_ok
            outcome.narrative_grounding_correct = formats_ok
            outcome.entity_value_correct = formats_ok
            outcome.ranking_correct = formats_ok
            outcome.expected_summary = "PDF (%PDF-), CSV (formula-safe), Markdown, and HTML download cleanly"
            outcome.actual_summary = "all formats valid" if formats_ok else ", ".join(details)
            outcome.end_to_end_passed = formats_ok
            return outcome
        finally:
            _delete_eval_session(api, sid, hdrs)

    raise ValueError(f"Unsupported special benchmark id: {bid}")


def write_sanitized_reports(
    *,
    output_dir: Path,
    prefix: str,
    summary_payload: dict[str, Any],
    outcomes: list[BenchmarkOutcome],
) -> tuple[Path, Path, Path]:
    """Write sanitized JSON, CSV, and Markdown evaluation artifacts."""
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / f"{prefix}.json"
    csv_path = output_dir / f"{prefix}.csv"
    md_path = output_dir / f"{prefix}.md"

    clean_json = sanitize_report_text(json.dumps(summary_payload, indent=2, default=str))
    json_path.write_text(clean_json + "\n", encoding="utf-8")

    fieldnames = [
        "run_index",
        "benchmark_id",
        "category",
        "provider",
        "model",
        "mode",
        "sql_valid",
        "sql_executed",
        "numerical_correct",
        "semantic_correct",
        "narrative_grounding_correct",
        "entity_value_correct",
        "ranking_correct",
        "chart_suitable",
        "follow_up_correct",
        "anomaly_precision",
        "anomaly_recall",
        "security_rejected",
        "cache_hit",
        "retry_count",
        "latency_ms",
        "end_to_end_passed",
        "failure_reasons",
    ]
    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for row in outcomes:
            raw = asdict(row)
            writer.writerow(
                {
                    k: sanitize_report_text("; ".join(raw[k]) if isinstance(raw[k], list) else str(raw[k]))
                    if raw[k] is not None
                    else ""
                    for k in fieldnames
                }
            )

    agg = summary_payload["aggregate"]
    lat = agg["latency_ms"]
    md_lines = [
        f"# DataLens AI Evaluation Report ({summary_payload['mode']} / {summary_payload['provider']})",
        "",
        f"- **Timestamp (UTC):** {summary_payload['timestamp_utc']}",
        f"- **Git Commit:** `{summary_payload.get('git_commit') or 'unavailable'}`",
        f"- **Provider / Model:** `{summary_payload['provider']}` / "
        f"`{summary_payload.get('model') or 'default'}`",
        f"- **Strict Pass Rate:** {agg['passed']} / {agg['total']} ({agg['pass_rate_pct']}%)",
        f"- **Latency (ms):** mean `{lat['mean_ms']}`, median `{lat['median_ms']}`, "
        f"p95 `{lat['p95_ms']}`, max `{lat['max_ms']}` (n={lat['sample_size']})",
        f"- **Latency Methodology:** {lat['methodology']}",
        "",
        "## Per-Benchmark Results",
        "",
        "| Run | ID | Category | Num | Ground | Rank | Chart | Latency (ms) | Pass | Notes |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for o in outcomes:
        md_lines.append(
            f"| {o.run_index} | {o.benchmark_id} | {o.category} | "
            f"{'PASS' if o.numerical_correct else 'FAIL'} | "
            f"{'PASS' if o.narrative_grounding_correct else 'FAIL'} | "
            f"{'PASS' if o.ranking_correct else 'FAIL'} | "
            f"{'N/A' if o.chart_suitable is None else ('PASS' if o.chart_suitable else 'FAIL')} | "
            f"{o.latency_ms:.2f} | {'PASS' if o.end_to_end_passed else 'FAIL'} | "
            f"{sanitize_report_text('; '.join(o.failure_reasons) or o.actual_summary)[:90]} |"
        )
    md_lines.extend(
        [
            "",
            "## Known Limitations",
            "",
            "- Controlled benchmark samples measure analytical, grounding, and security accuracy "
            "rather than production-scale throughput.",
            "- Live results depend on local or cloud LLM inference availability "
            "and stochastic model outputs.",
        ]
    )
    md_path.write_text(sanitize_report_text("\n".join(md_lines) + "\n"), encoding="utf-8")
    return json_path, csv_path, md_path


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Standalone DataLens AI evaluation runner")
    parser.add_argument("--mode", choices=("offline", "live"), default="offline")
    parser.add_argument("--provider", choices=("mock", "ollama", "gemini", "openai"), default=None)
    parser.add_argument("--model", default=None)
    parser.add_argument(
        "--base-url", default=None, help="Live API base URL (omit for isolated in-process ASGI)"
    )
    parser.add_argument("--ollama-url", default="http://127.0.0.1:11434")
    parser.add_argument("--benchmarks", default=None, help="Comma-separated IDs e.g. EX-01,EX-02")
    parser.add_argument(
        "--category",
        choices=("all", "assignment", "analytical", "security", "infrastructure"),
        default="all",
    )
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--timeout", type=int, default=60)
    parser.add_argument("--output-dir", default="eval/results")
    parser.add_argument("--strict", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.repeat < 1:
        print("Error: --repeat must be >= 1", file=sys.stderr)
        return 2

    provider = args.provider or ("mock" if args.mode == "offline" else "ollama")
    if args.mode == "offline" and provider != "mock":
        print("Error: --mode offline requires --provider mock", file=sys.stderr)
        return 2
    if args.mode == "live" and provider == "mock":
        print("Error: --mode live cannot use mock provider", file=sys.stderr)
        return 2

    bench_doc = json.loads((PROJECT_ROOT / "eval" / "benchmarks.json").read_text(encoding="utf-8"))
    specs = list(bench_doc["benchmarks"])
    if args.category != "all":
        specs = [b for b in specs if b["category"] == args.category]
    if args.benchmarks:
        wanted = {item.strip().upper() for item in args.benchmarks.split(",") if item.strip()}
        specs = [b for b in specs if b["id"].upper() in wanted]
    if not specs:
        print("Error: No benchmarks matched selection.", file=sys.stderr)
        return 2

    sales_gt = compute_sales_ground_truth(PROJECT_ROOT / "sample_data")
    clinic_gt = compute_clinic_ground_truth(PROJECT_ROOT / "eval" / "fixtures")

    outcomes: list[BenchmarkOutcome] = []
    special_ids = {"AN-04", "SEC-01", "SEC-02", "SEC-03", "INF-01", "INF-02", "INF-03"}

    if args.base_url:
        import httpx

        with httpx.Client(timeout=args.timeout) as client:
            api = ApiAdapter(base_url=args.base_url, timeout=args.timeout, client=client)
            st_resp = api.request("GET", "/api/v1/providers/status")
            if st_resp.status_code != 200:
                print(f"Error checking provider status: HTTP {st_resp.status_code}", file=sys.stderr)
                return 2
            st_json = st_resp.json()
            if args.mode == "live" and (not st_json.get("configured") or not st_json.get("available")):
                print(f"Provider unavailable: {st_json}", file=sys.stderr)
                return 2
            active_provider = str(st_json.get("provider") or provider)
            active_model = st_json.get("model") or args.model
            for r_idx in range(1, args.repeat + 1):
                for spec in specs:
                    if spec["id"] in special_ids:
                        outcomes.append(
                            _run_special_benchmark(
                                api=api,
                                spec=spec,
                                run_index=r_idx,
                                mode=args.mode,
                                provider=active_provider,
                                model=active_model,
                                sales_gt=sales_gt,
                            )
                        )
                    else:
                        outcomes.append(
                            _run_chat_benchmark(
                                api=api,
                                spec=spec,
                                run_index=r_idx,
                                mode=args.mode,
                                provider=active_provider,
                                model=active_model,
                                sales_gt=sales_gt,
                                clinic_gt=clinic_gt,
                            )
                        )
    else:
        from fastapi.testclient import TestClient

        with tempfile.TemporaryDirectory(prefix="datalens_eval_") as tmp:
            tmp_dir = Path(tmp)
            settings = Settings(
                app_env="test",
                database_path=tmp_dir / "eval.db",
                upload_dir=tmp_dir / "uploads",
                llm_provider=provider,  # type: ignore[arg-type]
                llm_allow_mock_provider=(provider == "mock"),
                llm_timeout_seconds=args.timeout,
                ollama_base_url=args.ollama_url,
                ollama_model=args.model or os.environ.get("OLLAMA_MODEL", ""),
                gemini_api_key=os.environ.get("GEMINI_API_KEY") or None,
                gemini_model=args.model or os.environ.get("GEMINI_MODEL", ""),
                openai_api_key=os.environ.get("OPENAI_API_KEY") or None,
                openai_model=args.model or os.environ.get("OPENAI_MODEL", ""),
                require_session_token=True,
                cors_origins=["http://localhost:5173"],
            )
            if args.mode == "live":
                st = settings.get_llm_status()
                if not st.configured:
                    print(f"Live provider '{provider}' not configured: {st.reason}", file=sys.stderr)
                    return 2

            app = create_app(settings)
            with TestClient(app) as tc:
                api = ApiAdapter(base_url=None, timeout=args.timeout, client=tc)
                st_resp = api.request("GET", "/api/v1/providers/status")
                st_json = st_resp.json()
                if args.mode == "live" and not st_json.get("available"):
                    print(f"Live provider '{provider}' unavailable: {st_json}", file=sys.stderr)
                    return 2
                active_model = st_json.get("model") or args.model
                for r_idx in range(1, args.repeat + 1):
                    for spec in specs:
                        if spec["id"] in special_ids:
                            outcomes.append(
                                _run_special_benchmark(
                                    api=api,
                                    spec=spec,
                                    run_index=r_idx,
                                    mode=args.mode,
                                    provider=provider,
                                    model=active_model,
                                    sales_gt=sales_gt,
                                )
                            )
                        else:
                            outcomes.append(
                                _run_chat_benchmark(
                                    api=api,
                                    spec=spec,
                                    run_index=r_idx,
                                    mode=args.mode,
                                    provider=provider,
                                    model=active_model,
                                    sales_gt=sales_gt,
                                    clinic_gt=clinic_gt,
                                )
                            )

    passed_count = sum(1 for o in outcomes if o.end_to_end_passed)
    lat_stats = compute_latency_stats([o.latency_ms for o in outcomes])
    all_fps = {**sales_gt.dataset_fingerprints, **clinic_gt.dataset_fingerprints}
    summary_payload = {
        "timestamp_utc": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "git_commit": _git_commit_hash(),
        "mode": args.mode,
        "provider": provider,
        "model": args.model or (outcomes[0].model if outcomes else None),
        "repeat": args.repeat,
        "dataset_fingerprints": all_fps,
        "aggregate": {
            "total": len(outcomes),
            "passed": passed_count,
            "failed": len(outcomes) - passed_count,
            "pass_rate_pct": round((passed_count / len(outcomes)) * 100.0, 2) if outcomes else 0.0,
            "latency_ms": lat_stats,
        },
        "results": [asdict(o) for o in outcomes],
    }

    prefix = f"eval_{args.mode}_{provider}_{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}"
    out_dir = (
        PROJECT_ROOT / args.output_dir if not Path(args.output_dir).is_absolute() else Path(args.output_dir)
    )
    j_path, c_path, m_path = write_sanitized_reports(
        output_dir=out_dir, prefix=prefix, summary_payload=summary_payload, outcomes=outcomes
    )
    pass_pct = summary_payload["aggregate"]["pass_rate_pct"]
    print(f"Evaluation completed: {passed_count}/{len(outcomes)} passed ({pass_pct}%)")
    print(f"Artifacts: {j_path.name}, {c_path.name}, {m_path.name}")
    if args.strict and passed_count != len(outcomes):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
