# DataLens AI Evaluation Report (live / ollama)

- **Timestamp (UTC):** 2026-12-17T10:24:30.083378Z
- **Git Commit:** `unavailable`
- **Provider / Model:** `ollama` / `qwen3.5:4b`
- **Strict Pass Rate:** 18 / 18 (100.0%)
- **Latency (ms):** mean `13427.3`, median `14745.05`, p95 `19195.94`, max `20746.79` (n=18)
- **Latency Methodology:** Computed over 18 benchmark observation(s) using mean, exact median, and Type-7 linear-interpolated 95th percentile (idx = 0.95*(n-1)). Represents controlled functional benchmark latency, not a production-scale load test.

## Per-Benchmark Results

| Run | ID | Category | Num | Ground | Rank | Chart | Latency (ms) | Pass | Notes |
|---|---|---|---|---|---|---|---|---|---|
| 1 | EX-01 | assignment | PASS | PASS | PASS | PASS | 20746.79 | PASS | {'region': 'North', 'total_revenue': 215956.2} |
| 1 | EX-02 | assignment | PASS | PASS | PASS | PASS | 11743.13 | PASS | rows=12, jan_misclaimed_low=False, answer=Within the returned sample of twelve months from |
| 1 | EX-03 | assignment | PASS | PASS | PASS | PASS | 14645.27 | PASS | rows=[{'product_id': 'P007', 'product_name': 'Legacy Thermal Printer', 'total_profit': -27 |
| 1 | EX-04 | assignment | PASS | PASS | PASS | PASS | 17648.50 | PASS | Actual: ['C001', 'C004', 'C007', 'C002', 'C010'] |
| 1 | EX-05 | assignment | PASS | PASS | PASS | N/A | 4385.24 | PASS | Returned SQL: SELECT region, ROUND(SUM(revenue), 2) AS total_revenue FROM sales GROUP BY r |
| 1 | EX-06 | assignment | PASS | PASS | PASS | N/A | 15865.81 | PASS | Flagged=20 (tp=2, recall=1.0, iqr_overlap_prec=0.4) |
| 2 | EX-01 | assignment | PASS | PASS | PASS | PASS | 11244.58 | PASS | {'region': 'North', 'total_revenue': 215956.2} |
| 2 | EX-02 | assignment | PASS | PASS | PASS | PASS | 12032.69 | PASS | rows=12, jan_misclaimed_low=False, answer=Monthly revenue from January to December 2025 sh |
| 2 | EX-03 | assignment | PASS | PASS | PASS | PASS | 15465.74 | PASS | rows=[{'product_id': 'P007', 'product_name': 'Legacy Thermal Printer', 'total_profit': -27 |
| 2 | EX-04 | assignment | PASS | PASS | PASS | PASS | 18922.26 | PASS | Actual: ['C001', 'C004', 'C007', 'C002', 'C010'] |
| 2 | EX-05 | assignment | PASS | PASS | PASS | N/A | 4349.16 | PASS | Returned SQL: SELECT region, ROUND(SUM(revenue), 2) AS total_revenue FROM sales GROUP BY r |
| 2 | EX-06 | assignment | PASS | PASS | PASS | N/A | 16012.35 | PASS | Flagged=20 (tp=2, recall=1.0, iqr_overlap_prec=0.4) |
| 3 | EX-01 | assignment | PASS | PASS | PASS | PASS | 11206.32 | PASS | {'region': 'North', 'total_revenue': 215956.2} |
| 3 | EX-02 | assignment | PASS | PASS | PASS | PASS | 12801.55 | PASS | rows=12, jan_misclaimed_low=False, answer=Within the returned sample period (January 2025  |
| 3 | EX-03 | assignment | PASS | PASS | PASS | PASS | 14844.82 | PASS | rows=[{'product_id': 'P007', 'product_name': 'Legacy Thermal Printer', 'total_profit': -27 |
| 3 | EX-04 | assignment | PASS | PASS | PASS | PASS | 17935.88 | PASS | Actual: ['C001', 'C004', 'C007', 'C002', 'C010'] |
| 3 | EX-05 | assignment | PASS | PASS | PASS | N/A | 4348.79 | PASS | Returned SQL: SELECT region, SUM(revenue) AS total_revenue FROM sales GROUP BY region ORDE |
| 3 | EX-06 | assignment | PASS | PASS | PASS | N/A | 17492.51 | PASS | Flagged=20 (tp=2, recall=1.0, iqr_overlap_prec=0.4) |

## Known Limitations

- Controlled benchmark samples measure analytical, grounding, and security accuracy rather than production-scale throughput.
- Live results depend on local or cloud LLM inference availability and stochastic model outputs.
