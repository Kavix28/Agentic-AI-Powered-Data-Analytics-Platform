"""Independent CSV ground-truth computations for DataLens AI evaluation (no app imports)."""

from __future__ import annotations

import csv
import hashlib
import math
import statistics
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any


def compute_dataset_fingerprints(paths: list[Path]) -> dict[str, str]:
    """Return deterministic SHA-256 hex digests keyed by relative filename."""
    out: dict[str, str] = {}
    for path in sorted(paths, key=lambda p: p.name):
        h = hashlib.sha256()
        h.update(path.read_bytes())
        out[path.name] = h.hexdigest()[:16]
    return out


def _read_csv_rows(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def _iqr_anomalies(rows: list[dict[str, str]], id_col: str, numeric_cols: list[str]) -> set[str]:
    """Independent Tukey 1.5*IQR outlier detection directly from CSV numbers."""
    flagged: set[str] = set()
    for col in numeric_cols:
        pairs: list[tuple[str, float]] = []
        for row in rows:
            raw = (row.get(col) or "").strip()
            try:
                val = float(raw)
            except ValueError:
                continue
            if math.isfinite(val):
                pairs.append(((row.get(id_col) or "").strip(), val))
        if len(pairs) < 4:
            continue
        sorted_vals = sorted(v for _, v in pairs)
        n = len(sorted_vals)
        q1 = sorted_vals[n // 4]
        q3 = sorted_vals[(3 * n) // 4]
        iqr = q3 - q1
        if iqr <= 0:
            continue
        low = q1 - 1.5 * iqr
        high = q3 + 1.5 * iqr
        for rid, val in pairs:
            if val < low or val > high:
                flagged.add(rid)
    return flagged


@dataclass(frozen=True, slots=True)
class SalesGroundTruth:
    """Ground truth independently derived from sample_data CSVs."""

    dataset_fingerprints: dict[str, str]
    order_count: int
    total_revenue: float
    total_profit: float
    ex01_ranking: list[dict[str, Any]]
    ex01_top_region: str
    ex01_top_revenue: float
    ex02_monthly: list[dict[str, Any]]
    ex02_max_month: str
    ex02_max_revenue: float
    ex02_min_month: str
    ex02_min_revenue: float
    ex03_underperforming: list[dict[str, Any]]
    ex04_top5_customers: list[dict[str, Any]]
    ex06_injected_order_ids: frozenset[str]
    ex06_iqr_order_ids: frozenset[str]
    category_revenue: dict[str, float]
    quality_row_count: int
    quality_duplicate_count: int
    quality_empty_col: str


def compute_sales_ground_truth(sample_dir: Path) -> SalesGroundTruth:
    """Compute exact expected metrics by scanning CSVs directly."""
    sales_path = sample_dir / "sales.csv"
    cust_path = sample_dir / "customers.csv"
    prod_path = sample_dir / "products.csv"
    qual_path = sample_dir / "sales_with_quality_issues.csv"

    sales_rows = _read_csv_rows(sales_path)
    cust_rows = _read_csv_rows(cust_path)
    prod_rows = _read_csv_rows(prod_path)
    qual_rows = _read_csv_rows(qual_path)

    cust_names = {r["customer_id"]: r["customer_name"] for r in cust_rows}
    prod_info = {r["product_id"]: r for r in prod_rows}

    rev_by_region: dict[str, float] = defaultdict(float)
    cnt_by_region: dict[str, int] = defaultdict(int)
    rev_by_month: dict[str, float] = defaultdict(float)
    cnt_by_month: dict[str, int] = defaultdict(int)
    profit_by_prod: dict[str, float] = defaultdict(float)
    rev_by_prod: dict[str, float] = defaultdict(float)
    rev_by_cust: dict[str, float] = defaultdict(float)
    cnt_by_cust: dict[str, int] = defaultdict(int)
    rev_by_cat: dict[str, float] = defaultdict(float)

    total_rev = 0.0
    total_profit = 0.0
    for r in sales_rows:
        rev = float(r["revenue"])
        prof = float(r["profit"])
        reg = r["region"]
        mo = r["order_date"][:7]
        pid = r["product_id"]
        cid = r["customer_id"]
        cat = prod_info[pid]["category"]

        total_rev += rev
        total_profit += prof
        rev_by_region[reg] += rev
        cnt_by_region[reg] += 1
        rev_by_month[mo] += rev
        cnt_by_month[mo] += 1
        profit_by_prod[pid] += prof
        rev_by_prod[pid] += rev
        rev_by_cust[cid] += rev
        cnt_by_cust[cid] += 1
        rev_by_cat[cat] += rev

    ex01_ranking = sorted(
        [
            {"region": reg, "total_revenue": round(val, 2), "order_count": cnt_by_region[reg]}
            for reg, val in rev_by_region.items()
        ],
        key=lambda item: item["total_revenue"],
        reverse=True,
    )

    ex02_monthly = sorted(
        [
            {"month": mo, "total_revenue": round(val, 2), "order_count": cnt_by_month[mo]}
            for mo, val in rev_by_month.items()
        ],
        key=lambda item: item["month"],
    )
    max_mo_row = max(ex02_monthly, key=lambda item: item["total_revenue"])
    min_mo_row = min(ex02_monthly, key=lambda item: item["total_revenue"])

    ex03_under = sorted(
        [
            {
                "product_id": pid,
                "product_name": prod_info[pid]["product_name"],
                "total_profit": round(val, 2),
                "total_revenue": round(rev_by_prod[pid], 2),
            }
            for pid, val in profit_by_prod.items()
            if round(val, 2) < 0
        ],
        key=lambda item: item["total_profit"],
    )

    ex04_top5 = sorted(
        [
            {
                "customer_id": cid,
                "customer_name": cust_names[cid],
                "total_revenue": round(val, 2),
                "order_count": cnt_by_cust[cid],
            }
            for cid, val in rev_by_cust.items()
        ],
        key=lambda item: item["total_revenue"],
        reverse=True,
    )[:5]

    iqr_ids = _iqr_anomalies(sales_rows, "order_id", ["quantity", "revenue", "cost", "profit"])

    seen_qual: set[tuple[tuple[str, str], ...]] = set()
    dup_count = 0
    for q in qual_rows:
        sig = tuple(sorted(q.items()))
        if sig in seen_qual:
            dup_count += 1
        seen_qual.add(sig)

    return SalesGroundTruth(
        dataset_fingerprints=compute_dataset_fingerprints([sales_path, cust_path, prod_path, qual_path]),
        order_count=len(sales_rows),
        total_revenue=round(total_rev, 2),
        total_profit=round(total_profit, 2),
        ex01_ranking=ex01_ranking,
        ex01_top_region=str(ex01_ranking[0]["region"]),
        ex01_top_revenue=float(ex01_ranking[0]["total_revenue"]),
        ex02_monthly=ex02_monthly,
        ex02_max_month=str(max_mo_row["month"]),
        ex02_max_revenue=float(max_mo_row["total_revenue"]),
        ex02_min_month=str(min_mo_row["month"]),
        ex02_min_revenue=float(min_mo_row["total_revenue"]),
        ex03_underperforming=ex03_under,
        ex04_top5_customers=ex04_top5,
        # Intentionally injected synthetic benchmark outliers documented in sample_data/README.md
        ex06_injected_order_ids=frozenset({"ORD-1157", "ORD-1158"}),
        ex06_iqr_order_ids=frozenset(iqr_ids),
        category_revenue={k: round(v, 2) for k, v in rev_by_cat.items()},
        quality_row_count=len(qual_rows),
        quality_duplicate_count=dup_count,
        quality_empty_col="empty_notes",
    )


@dataclass(frozen=True, slots=True)
class ClinicGroundTruth:
    """Ground truth independently derived from non-retail clinic_services fixtures."""

    dataset_fingerprints: dict[str, str]
    underperforming_services: list[dict[str, Any]]
    monthly_billing: list[dict[str, Any]]
    max_month: str
    max_billing: float
    min_month: str
    min_billing: float


def compute_clinic_ground_truth(fixtures_dir: Path) -> ClinicGroundTruth:
    """Compute exact expectations directly from eval/fixtures/clinic_*.csv."""
    srv_path = fixtures_dir / "clinic_services.csv"
    prv_path = fixtures_dir / "clinic_providers.csv"
    rows = _read_csv_rows(srv_path)

    surplus_by_srv: dict[str, float] = defaultdict(float)
    billing_by_mo: dict[str, float] = defaultdict(float)

    for r in rows:
        srv = r["service_code"]
        mo = r["visit_date"][:7]
        surplus_by_srv[srv] += float(r["net_surplus"])
        billing_by_mo[mo] += float(r["billing_usd"])

    under = sorted(
        [
            {"service_code": s, "total_net_surplus": round(v, 2)}
            for s, v in surplus_by_srv.items()
            if round(v, 2) < 0
        ],
        key=lambda item: item["total_net_surplus"],
    )
    monthly = sorted(
        [{"month": mo, "total_billing_usd": round(v, 2)} for mo, v in billing_by_mo.items()],
        key=lambda item: item["month"],
    )
    max_m = max(monthly, key=lambda item: item["total_billing_usd"])
    min_m = min(monthly, key=lambda item: item["total_billing_usd"])

    return ClinicGroundTruth(
        dataset_fingerprints=compute_dataset_fingerprints([srv_path, prv_path]),
        underperforming_services=under,
        monthly_billing=monthly,
        max_month=str(max_m["month"]),
        max_billing=float(max_m["total_billing_usd"]),
        min_month=str(min_m["month"]),
        min_billing=float(min_m["total_billing_usd"]),
    )


def compute_latency_stats(latencies_ms: list[float]) -> dict[str, Any]:
    """Compute mean, median, linear-interpolated P95, and max latency with methodology disclosure."""
    if not latencies_ms:
        return {
            "sample_size": 0,
            "mean_ms": 0.0,
            "median_ms": 0.0,
            "p95_ms": 0.0,
            "max_ms": 0.0,
            "methodology": "No timed benchmark observations recorded.",
        }
    vals = sorted(float(v) for v in latencies_ms)
    n = len(vals)
    # Continuous Type-7 linear interpolation (same convention as NumPy percentile): idx = 0.95 * (n - 1)
    pos = 0.95 * (n - 1)
    lo = int(pos)
    hi = min(lo + 1, n - 1)
    frac = pos - lo
    p95 = vals[lo] + frac * (vals[hi] - vals[lo])
    return {
        "sample_size": n,
        "mean_ms": round(statistics.mean(vals), 2),
        "median_ms": round(statistics.median(vals), 2),
        "p95_ms": round(p95, 2),
        "max_ms": round(max(vals), 2),
        "methodology": (
            f"Computed over {n} benchmark observation(s) using mean, exact median, and Type-7 "
            "linear-interpolated 95th percentile (idx = 0.95*(n-1)). Represents controlled functional "
            "benchmark latency, not a production-scale load test."
        ),
    }
