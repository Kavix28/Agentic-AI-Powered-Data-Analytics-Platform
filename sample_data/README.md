# DataLens AI — Deterministic Sample Datasets

All datasets in this directory are **100% synthetic** and generated deterministically with fixed seed `42` via [`scripts/generate_sample_data.py`](../scripts/generate_sample_data.py).

## Files

1. **`sales.csv`** (158 retail order transactions across 2025-01 to 2025-12)
   - Columns: `order_id`, `order_date`, `customer_id`, `product_id`, `region`, `quantity`, `unit_price`, `discount`, `revenue`, `cost`, `profit`
2. **`customers.csv`** (15 fictional B2B/SMB customer accounts)
   - Columns: `customer_id`, `customer_name`, `customer_segment`, `city`, `region`, `signup_date`
3. **`products.csv`** (8 fictional retail/office products)
   - Columns: `product_id`, `product_name`, `category`, `subcategory`, `unit_cost`
4. **`sales_with_quality_issues.csv`** (32 rows containing deliberate schema & data quality defects)
   - Includes missing `region`/`revenue` values, 2 exact duplicate rows, a constant column (`currency`), a leading-zero identifier (`postal_code`), a mixed-type column (`quantity_raw`), ambiguous `DD/MM`/`MM/DD` dates (`legacy_date`), an all-null column (`empty_notes`), and a far-future date (`2099-01-15`).
5. **`eval_ground_truth.json`**
   - Independently computed expected aggregates and rankings produced directly via pure Python arithmetic in `scripts/generate_sample_data.py` (never generated using DuckDB or SQLGlot).

## Relationships

- `sales.customer_id` -> `customers.customer_id` (`many_to_one`)
- `sales.product_id` -> `products.product_id` (`many_to_one`)

## Calculation Formulas

- `revenue = round(quantity * unit_price * (1 - discount), 2)`
- `cost = round(quantity * unit_cost, 2)`
- `profit = round(revenue - cost, 2)`

## Injected Anomalies (`sales.csv`)

- **`ORD-1157` (Revenue Spike):** `quantity = 120` on `UltraWide 34 Monitor` (`P003`) generating high bulk revenue in `2025-11`.
- **`ORD-1158` (Negative Profit / Discount Outlier):** `discount = 0.65` (`quantity = 30`) on `Legacy Thermal Printer` (`P007`) producing deep negative profit in `2025-08`.
