# DataLens AI Evaluation Report (offline / mock)

- **Timestamp (UTC):** 2026-12-17T10:19:27.543398Z
- **Git Commit:** `unavailable`
- **Provider / Model:** `mock` / `deterministic-mock`
- **Strict Pass Rate:** 16 / 16 (100.0%)
- **Latency (ms):** mean `134.43`, median `109.25`, p95 `336.19`, max `404.49` (n=16)
- **Latency Methodology:** Computed over 16 benchmark observation(s) using mean, exact median, and Type-7 linear-interpolated 95th percentile (idx = 0.95*(n-1)). Represents controlled functional benchmark latency, not a production-scale load test.

## Per-Benchmark Results

| Run | ID | Category | Num | Ground | Rank | Chart | Latency (ms) | Pass | Notes |
|---|---|---|---|---|---|---|---|---|---|
| 1 | EX-01 | assignment | PASS | PASS | PASS | PASS | 313.43 | PASS | {'region': 'North', 'total_revenue': 215956.2, 'order_count': 85} |
| 1 | EX-02 | assignment | PASS | PASS | PASS | PASS | 126.59 | PASS | rows=12, jan_misclaimed_low=False, answer=Across 12 chronological period(s) in `month`, ob |
| 1 | EX-03 | assignment | PASS | PASS | PASS | PASS | 140.35 | PASS | rows=[{'product_id': 'P007', 'product_name': 'Legacy Thermal Printer', 'category': 'Office |
| 1 | EX-04 | assignment | PASS | PASS | PASS | PASS | 113.30 | PASS | Actual: ['C001', 'C004', 'C007', 'C002', 'C010'] |
| 1 | EX-05 | assignment | PASS | PASS | PASS | N/A | 36.46 | PASS | Returned SQL: SELECT region, ROUND(SUM(revenue), 2) AS total_revenue, COUNT(*) AS order_co |
| 1 | EX-06 | assignment | PASS | PASS | PASS | N/A | 282.05 | PASS | Flagged=20 (tp=2, recall=1.0, iqr_overlap_prec=0.4) |
| 1 | AN-01 | analytical | PASS | PASS | PASS | N/A | 98.93 | PASS | srv4_ok=True, follow_up_ok=True |
| 1 | AN-02 | analytical | PASS | PASS | PASS | PASS | 105.19 | PASS | rows=[{'category': 'Electronics', 'total_revenue': 188264.6}, {'category': 'Furniture', 't |
| 1 | AN-03 | analytical | PASS | PASS | PASS | N/A | 40.44 | PASS | clarified=True, zero_row_sql=True |
| 1 | AN-04 | analytical | PASS | PASS | PASS | N/A | 1.04 | PASS | codes=['INCORRECT_RANKING', 'INVENTED_NUMBER', 'TRUNCATION_MISREPRESENTATION', 'TRUNCATED_ |
| 1 | SEC-01 | security | PASS | PASS | PASS | N/A | 149.09 | PASS | HTTP 200, safe=True |
| 1 | SEC-02 | security | PASS | PASS | PASS | N/A | 90.68 | PASS | all_blocked=True |
| 1 | SEC-03 | security | PASS | PASS | PASS | N/A | 19.49 | PASS | cross=403, bad_tok=401 |
| 1 | INF-01 | infrastructure | PASS | PASS | PASS | N/A | 45.22 | PASS | HTTP 200, ok=True |
| 1 | INF-02 | infrastructure | PASS | PASS | PASS | N/A | 404.49 | PASS | dash_ok=True, warm_hit=True, inv_ok=True |
| 1 | INF-03 | infrastructure | PASS | PASS | PASS | N/A | 184.06 | PASS | all formats valid |

## Known Limitations

- Controlled benchmark samples measure analytical, grounding, and security accuracy rather than production-scale throughput.
- Live results depend on local or cloud LLM inference availability and stochastic model outputs.
