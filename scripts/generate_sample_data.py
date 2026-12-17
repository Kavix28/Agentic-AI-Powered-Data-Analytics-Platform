"""Deterministic sample dataset and independent ground-truth generator for DataLens AI.

Uses pure Python stdlib (csv, json, random.Random(42)) so ground-truth numbers
are computed completely independently from DuckDB, SQLGlot, and Pandas.
"""

from __future__ import annotations

import csv
import json
import random
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

SEED = 42
ROOT = Path(__file__).resolve().parent.parent
SAMPLE_DIR = ROOT / "sample_data"

CUSTOMERS = [
    ("C001", "Northstar Logistics Ltd", "Enterprise", "Manchester", "North", "2022-03-14"),
    ("C002", "Vanguard Retail Group", "Enterprise", "Leeds", "North", "2022-07-09"),
    ("C003", "Crestline Tech Co", "Mid-Market", "Bristol", "West", "2023-01-21"),
    ("C004", "Apex Healthcare Systems", "Enterprise", "Liverpool", "North", "2022-11-03"),
    ("C005", "Harborlight Studio", "SMB", "Cardiff", "West", "2023-06-18"),
    ("C006", "Oakridge Manufacturing", "Mid-Market", "Birmingham", "South", "2023-04-11"),
    ("C007", "Summit Financial Partners", "Enterprise", "Newcastle", "North", "2022-09-25"),
    ("C008", "Brightpath Education", "SMB", "Brighton", "South", "2024-02-02"),
    ("C009", "Eastgate Supply Corp", "Mid-Market", "Norwich", "East", "2023-08-19"),
    ("C010", "Pacific Horizon Media", "Enterprise", "Bath", "West", "2023-02-27"),
    ("C011", "Riverstone Builders", "SMB", "Southampton", "South", "2024-01-15"),
    ("C012", "Fenland Foods Ltd", "SMB", "Cambridge", "East", "2024-03-29"),
    ("C013", "Pennine Engineering", "Mid-Market", "Sheffield", "North", "2023-05-06"),
    ("C014", "Solent Marine Services", "Mid-Market", "Portsmouth", "South", "2023-10-12"),
    ("C015", "Broadland Retail Co", "SMB", "Ipswich", "East", "2024-04-08"),
]

# (product_id, product_name, category, subcategory, unit_cost, base_unit_price)
PRODUCTS = [
    ("P001", "CloudDock Pro Station", "Electronics", "Docking", 140.00, 240.00),
    ("P002", "ErgoMesh Executive Chair", "Furniture", "Seating", 190.00, 340.00),
    ("P003", "UltraWide 34 Monitor", "Electronics", "Displays", 280.00, 480.00),
    ("P004", "Acoustic Desk Panel Set", "Furniture", "Workspace", 65.00, 125.00),
    ("P005", "SmartHub Conference Kit", "Electronics", "Audio/Video", 160.00, 290.00),
    ("P006", "Modular Storage Cabinet", "Furniture", "Storage", 110.00, 210.00),
    ("P007", "Legacy Thermal Printer", "Office Supplies", "Printing", 120.00, 130.00),
    ("P008", "Basic Desk Lamp", "Office Supplies", "Lighting", 28.00, 34.00),
]

MONTH_WEIGHTS = {
    1: 8,
    2: 9,
    3: 10,
    4: 11,
    5: 12,
    6: 12,
    7: 11,
    8: 12,
    9: 14,
    10: 17,
    11: 19,
    12: 21,
}


def generate() -> dict:
    rng = random.Random(SEED)
    SAMPLE_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Write customers.csv
    customers_path = SAMPLE_DIR / "customers.csv"
    with customers_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["customer_id", "customer_name", "customer_segment", "city", "region", "signup_date"])
        writer.writerows(CUSTOMERS)

    # 2. Write products.csv
    products_path = SAMPLE_DIR / "products.csv"
    with products_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["product_id", "product_name", "category", "subcategory", "unit_cost"])
        for pid, pname, cat, subcat, unit_cost, _ in PRODUCTS:
            writer.writerow([pid, pname, cat, subcat, f"{unit_cost:.2f}"])

    # 3. Build deterministic sales rows
    product_map = {p[0]: p for p in PRODUCTS}
    customer_map = {c[0]: c for c in CUSTOMERS}
    vip_customers = ["C001", "C004", "C007", "C002", "C010"]
    other_customers = [c[0] for c in CUSTOMERS if c[0] not in vip_customers]
    strong_products = ["P001", "P002", "P003", "P004", "P005", "P006"]
    weak_products = ["P007", "P008"]

    sales_rows: list[dict] = []
    order_seq = 1001

    for month, count in MONTH_WEIGHTS.items():
        for i in range(count):
            day = min(28, 1 + ((i * 2 + rng.randint(0, 2)) % 28))
            order_dt = date(2025, month, day).isoformat()

            # Bias VIP customers & North region cleanly so rankings are unambiguous
            if rng.random() < 0.58:
                # Deterministic tier spread across VIPs
                tier_pick = rng.choices(vip_customers, weights=[34, 27, 21, 16, 12], k=1)[0]
                cust_id = tier_pick
            else:
                cust_id = rng.choice(other_customers)

            cust_region = customer_map[cust_id][4]
            # 85% order in customer's home region, 15% weighted cross-region favoring North
            region = (
                cust_region
                if rng.random() < 0.85
                else rng.choices(["North", "West", "South", "East"], weights=[45, 25, 18, 12], k=1)[0]
            )

            if rng.random() < 0.14:
                prod_id = rng.choice(weak_products)
            else:
                prod_id = rng.choice(strong_products)

            _, _, _, _, unit_cost, unit_price = product_map[prod_id]
            if cust_id in vip_customers and prod_id in strong_products:
                qty_base = {"C001": 8, "C004": 7, "C007": 6, "C002": 5, "C010": 4}[cust_id]
                quantity = qty_base + rng.randint(0, 4) + (2 if month >= 10 else 0)
            elif prod_id in weak_products:
                quantity = rng.randint(1, 3)
            else:
                quantity = rng.randint(1, 5) + (1 if month >= 10 else 0)

            if prod_id == "P007":
                discount = rng.choice([0.30, 0.35, 0.40])
            elif prod_id == "P008":
                discount = rng.choice([0.20, 0.25])
            else:
                discount = rng.choice([0.00, 0.05, 0.10, 0.12])

            revenue = round(quantity * unit_price * (1.0 - discount), 2)
            cost = round(quantity * unit_cost, 2)
            profit = round(revenue - cost, 2)

            sales_rows.append(
                {
                    "order_id": f"ORD-{order_seq}",
                    "order_date": order_dt,
                    "customer_id": cust_id,
                    "product_id": prod_id,
                    "region": region,
                    "quantity": quantity,
                    "unit_price": round(unit_price, 2),
                    "discount": round(discount, 2),
                    "revenue": revenue,
                    "cost": cost,
                    "profit": profit,
                }
            )
            order_seq += 1

    # Deliberately inject 2 documented statistical anomalies
    # Anomaly 1: Extreme bulk electronics revenue spike (ORD-1157)
    p3_cost, p3_price = product_map["P003"][4], product_map["P003"][5]
    a1_qty, a1_disc = 120, 0.05
    a1_rev = round(a1_qty * p3_price * (1.0 - a1_disc), 2)
    a1_cost = round(a1_qty * p3_cost, 2)
    sales_rows.append(
        {
            "order_id": f"ORD-{order_seq}",
            "order_date": "2025-11-19",
            "customer_id": "C001",
            "product_id": "P003",
            "region": "North",
            "quantity": a1_qty,
            "unit_price": round(p3_price, 2),
            "discount": a1_disc,
            "revenue": a1_rev,
            "cost": a1_cost,
            "profit": round(a1_rev - a1_cost, 2),
        }
    )
    a1_id = f"ORD-{order_seq}"
    order_seq += 1

    # Anomaly 2: Extreme discount & deep negative profit outlier (ORD-1158)
    p7_cost, p7_price = product_map["P007"][4], product_map["P007"][5]
    a2_qty, a2_disc = 30, 0.65
    a2_rev = round(a2_qty * p7_price * (1.0 - a2_disc), 2)
    a2_cost = round(a2_qty * p7_cost, 2)
    sales_rows.append(
        {
            "order_id": f"ORD-{order_seq}",
            "order_date": "2025-08-14",
            "customer_id": "C009",
            "product_id": "P007",
            "region": "East",
            "quantity": a2_qty,
            "unit_price": round(p7_price, 2),
            "discount": a2_disc,
            "revenue": a2_rev,
            "cost": a2_cost,
            "profit": round(a2_rev - a2_cost, 2),
        }
    )
    a2_id = f"ORD-{order_seq}"

    sales_path = SAMPLE_DIR / "sales.csv"
    with sales_path.open("w", newline="", encoding="utf-8") as fh:
        fieldnames = [
            "order_id",
            "order_date",
            "customer_id",
            "product_id",
            "region",
            "quantity",
            "unit_price",
            "discount",
            "revenue",
            "cost",
            "profit",
        ]
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for row in sales_rows:
            writer.writerow(
                {
                    **row,
                    "unit_price": f"{row['unit_price']:.2f}",
                    "discount": f"{row['discount']:.2f}",
                    "revenue": f"{row['revenue']:.2f}",
                    "cost": f"{row['cost']:.2f}",
                    "profit": f"{row['profit']:.2f}",
                }
            )

    # 4. Write sales_with_quality_issues.csv (for quality & schema edge-case testing)
    quality_path = SAMPLE_DIR / "sales_with_quality_issues.csv"
    postal_codes = ["02139", "00501", "07030", "01801", "08540"]
    with quality_path.open("w", newline="", encoding="utf-8") as fh:
        q_fields = [
            "order_id",
            "order_date",
            "legacy_date",
            "expected_ship_date",
            "customer_id",
            "postal_code",
            "region",
            "quantity_raw",
            "revenue",
            "currency",
            "empty_notes",
        ]
        writer = csv.DictWriter(fh, fieldnames=q_fields)
        writer.writeheader()
        base_dt = date(2025, 1, 1)
        for idx in range(30):
            dt = base_dt + timedelta(days=idx * 5)
            # Ambiguous DD/MM vs MM/DD where both parts <= 12
            amb_a = f"{(idx % 12) + 1:02d}"
            amb_b = f"{((idx + 3) % 12) + 1:02d}"
            row = {
                "order_id": f"ORD-Q{idx + 1:03d}",
                "order_date": dt.isoformat(),
                "legacy_date": f"{amb_a}/{amb_b}/2025",
                "expected_ship_date": "2099-01-15" if idx == 12 else (dt + timedelta(days=3)).isoformat(),
                "customer_id": CUSTOMERS[idx % len(CUSTOMERS)][0],
                "postal_code": postal_codes[idx % len(postal_codes)],
                "region": "" if idx in (4, 19) else CUSTOMERS[idx % len(CUSTOMERS)][4],
                "quantity_raw": "TBD" if idx == 7 else ("N/A_TEXT" if idx == 21 else str((idx % 6) + 1)),
                "revenue": "" if idx in (2, 15) else f"{((idx % 6) + 1) * 120.50:.2f}",
                "currency": "USD",
                "empty_notes": "",
            }
            writer.writerow(row)
            if idx in (4, 10):
                # Inject 2 exact duplicate rows
                writer.writerow(row)

    # 5. Independently verify ground-truth aggregates using pure Python arithmetic
    rev_by_region: dict[str, float] = defaultdict(float)
    orders_by_region: dict[str, int] = defaultdict(int)
    rev_by_month: dict[str, float] = defaultdict(float)
    orders_by_month: dict[str, int] = defaultdict(int)
    rev_by_customer: dict[str, float] = defaultdict(float)
    orders_by_customer: dict[str, int] = defaultdict(int)
    perf_by_product: dict[str, dict[str, float | int]] = defaultdict(
        lambda: {"revenue": 0.0, "cost": 0.0, "profit": 0.0, "orders": 0, "units": 0}
    )

    total_revenue = 0.0
    total_profit = 0.0
    for row in sales_rows:
        reg = row["region"]
        month_key = row["order_date"][:7]
        cid = row["customer_id"]
        pid = row["product_id"]
        rev = row["revenue"]
        prof = row["profit"]

        total_revenue += rev
        total_profit += prof
        rev_by_region[reg] += rev
        orders_by_region[reg] += 1
        rev_by_month[month_key] += rev
        orders_by_month[month_key] += 1
        rev_by_customer[cid] += rev
        orders_by_customer[cid] += 1
        perf_by_product[pid]["revenue"] += rev
        perf_by_product[pid]["cost"] += row["cost"]
        perf_by_product[pid]["profit"] += prof
        perf_by_product[pid]["orders"] += 1
        perf_by_product[pid]["units"] += row["quantity"]

    region_ranking = [
        {"region": k, "total_revenue": round(v, 2), "order_count": orders_by_region[k]}
        for k, v in sorted(rev_by_region.items(), key=lambda kv: kv[1], reverse=True)
    ]
    monthly_trends = [
        {"month": k, "total_revenue": round(v, 2), "order_count": orders_by_month[k]}
        for k, v in sorted(rev_by_month.items())
    ]
    top_5_customers = [
        {
            "customer_id": cid,
            "customer_name": customer_map[cid][1],
            "customer_segment": customer_map[cid][2],
            "total_revenue": round(val, 2),
            "order_count": orders_by_customer[cid],
        }
        for cid, val in sorted(rev_by_customer.items(), key=lambda kv: kv[1], reverse=True)[:5]
    ]
    product_performance = [
        {
            "product_id": pid,
            "product_name": product_map[pid][1],
            "category": product_map[pid][2],
            "total_revenue": round(float(stats["revenue"]), 2),
            "total_cost": round(float(stats["cost"]), 2),
            "total_profit": round(float(stats["profit"]), 2),
            "order_count": int(stats["orders"]),
            "total_units": int(stats["units"]),
        }
        for pid, stats in sorted(perf_by_product.items(), key=lambda kv: float(kv[1]["profit"]))
    ]

    ground_truth = {
        "seed": SEED,
        "dataset_counts": {
            "sales_rows": len(sales_rows),
            "customers_rows": len(CUSTOMERS),
            "products_rows": len(PRODUCTS),
            "sales_with_quality_issues_rows": 32,
        },
        "formulas": {
            "revenue": "round(quantity * unit_price * (1 - discount), 2)",
            "cost": "round(quantity * unit_cost, 2)",
            "profit": "round(revenue - cost, 2)",
        },
        "overall_totals": {
            "total_revenue": round(total_revenue, 2),
            "total_profit": round(total_profit, 2),
            "order_count": len(sales_rows),
        },
        "ex_01_highest_revenue_region": {
            "top_region": region_ranking[0]["region"],
            "top_revenue": region_ranking[0]["total_revenue"],
            "ranking": region_ranking,
        },
        "ex_02_monthly_sales_trends": monthly_trends,
        "ex_03_underperforming_products": {
            "metric": "Ascending total_profit (products with negative or lowest cumulative profit)",
            "underperforming_ids": [p["product_id"] for p in product_performance if p["total_profit"] < 500],
            "ranking_ascending_by_profit": product_performance,
        },
        "ex_04_top_five_customers": top_5_customers,
        "ex_06_injected_anomalies": [
            {
                "order_id": a1_id,
                "reason": "Extreme bulk quantity (120 units) producing anomalous revenue spike",
                "revenue": a1_rev,
            },
            {
                "order_id": a2_id,
                "reason": "Extreme discount (65%) on Legacy Thermal Printer yielding deep negative profit",
                "profit": round(a2_rev - a2_cost, 2),
            },
        ],
    }

    gt_path = SAMPLE_DIR / "eval_ground_truth.json"
    gt_path.write_text(json.dumps(ground_truth, indent=2), encoding="utf-8")
    return ground_truth


if __name__ == "__main__":
    summary = generate()
    print(
        f"Generated sample_data: sales={summary['dataset_counts']['sales_rows']}, "
        f"top_region={summary['ex_01_highest_revenue_region']['top_region']} "
        f"({summary['ex_01_highest_revenue_region']['top_revenue']})"
    )
