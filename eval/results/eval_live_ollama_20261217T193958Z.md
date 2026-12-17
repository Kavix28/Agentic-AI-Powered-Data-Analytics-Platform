# DataLens AI Evaluation Report (live / ollama)

- **Timestamp (UTC):** 2026-12-17T19:39:58.081544Z
- **Git Commit:** `unavailable`
- **Provider / Model:** `ollama` / `qwen3.5:4b`
- **Strict Pass Rate:** 6 / 6 (100.0%)
- **Latency (ms):** mean `20151.72`, median `22085.86`, p95 `26049.44`, max `27272.16` (n=6)
- **Latency Methodology:** Computed over 6 benchmark observation(s) using mean, exact median, and Type-7 linear-interpolated 95th percentile (idx = 0.95*(n-1)). Represents controlled functional benchmark latency, not a production-scale load test.

## Per-Benchmark Results

| Run | ID | Category | Num | Ground | Rank | Chart | Latency (ms) | Pass | Notes |
|---|---|---|---|---|---|---|---|---|---|
| 1 | EX-01 | assignment | PASS | PASS | PASS | PASS | 27272.16 | PASS | {'region': 'North', 'total_revenue': 215956.2} |
| 1 | EX-02 | assignment | PASS | PASS | PASS | PASS | 22381.27 | PASS | rows=12, jan_misclaimed_low=False, answer=Based on the verified data from the 'sales' data |
| 1 | EX-03 | assignment | PASS | PASS | PASS | PASS | 22368.56 | PASS | rows=[{'product_id': 'P007', 'product_name': 'Legacy Thermal Printer', 'total_profit': -27 |
| 1 | EX-04 | assignment | PASS | PASS | PASS | PASS | 21803.16 | PASS | Actual: ['C001', 'C004', 'C007', 'C002', 'C010'] |
| 1 | EX-05 | assignment | PASS | PASS | PASS | N/A | 5523.91 | PASS | Returned SQL: SELECT region, ROUND(SUM(revenue), 2) AS total_revenue FROM sales GROUP BY r |
| 1 | EX-06 | assignment | PASS | PASS | PASS | N/A | 21561.29 | PASS | Flagged=20 (tp=2, recall=1.0, iqr_overlap_prec=0.4) |

## Known Limitations

- Controlled benchmark samples measure analytical, grounding, and security accuracy rather than production-scale throughput.
- Live results depend on local or cloud LLM inference availability and stochastic model outputs.
