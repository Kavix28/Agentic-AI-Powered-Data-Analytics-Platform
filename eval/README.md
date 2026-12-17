# DataLens AI Standalone Evaluation Framework

Reproducible benchmark suite evaluating analytical correctness, comparative narrative grounding, anomaly recall/precision, security isolation, and infrastructure features against actual DataLens AI backend APIs using independently computed CSV ground truth.

## Benchmark Categories

1. **Assignment Benchmarks (`assignment`, 6 cases):**
   - `EX-01`: Highest revenue region (`North = $215,956.20`)
   - `EX-02`: Monthly sales trends (`2025-11` peak `$90,230.30`, `2025-02` trough `$10,867.00`)
   - `EX-03`: Underperforming products via negative cumulative profit (`P007 = -$2,719.00`, `P008 = -$27.90`)
   - `EX-04`: Top five customers via multi-table join (`C001, C004, C007, C002, C010`)
   - `EX-05`: Exact SQL retrieval from controlled preceding conversation context
   - `EX-06`: Statistical anomaly detection on intentionally injected outliers (`ORD-1157`, `ORD-1158`)
2. **Extended Analytical Cases (`analytical`, 4 cases):**
   - `AN-01`: Non-retail healthcare schema (`clinic_services.csv` + `clinic_providers.csv`) & unsorted date trend extrema
   - `AN-02`: Confirmed multi-table category revenue join (`Electronics`, `Furniture`, `Office Supplies`)
   - `AN-03`: Ambiguous metric-free dataset (`sensor_metrics.csv`) clarification without guessing
   - `AN-04`: Adversarial narrative grounding checks (swapped extrema, invented figures, wrong entity bindings, truncated global claims)
3. **Security Cases (`security`, 3 cases):**
   - `SEC-01`: CSV-embedded prompt injection resilience
   - `SEC-02`: SQLGlot AST blocking (`DROP`, `read_csv_auto`, `PRAGMA`, stacked statements, `CROSS JOIN`)
   - `SEC-03`: Cross-session isolation (`403`) & `X-Session-Token` enforcement (`401`/`403`)
4. **Infrastructure Cases (`infrastructure`, 3 cases):**
   - `INF-01`: Deterministic data quality checks on `sales_with_quality_issues.csv`
   - `INF-02`: Automatic dashboard KPI totals & SQLite cache hit/invalidation lifecycle
   - `INF-03`: PDF (`%PDF-`), CSV, Markdown, and HTML report generation and confined download

## Quick Usage

### 1. Deterministic Offline Mode (No API keys, internet, or Ollama required)

```powershell
cd "D:\PROJECTS\DataLens AI"
backend\.venv\Scripts\python.exe eval/run_eval.py --mode offline --strict
```

### 2. Live Local Ollama Mode

```powershell
backend\.venv\Scripts\python.exe eval/run_eval.py --mode live --provider ollama --model qwen3.5:4b --category assignment --repeat 3 --output-dir eval/results
```

### 3. Live Against Running HTTP Server / Docker Reverse Proxy

```powershell
backend\.venv\Scripts\python.exe eval/run_eval.py --mode live --provider ollama --model qwen3.5:4b --base-url http://localhost:3000 --benchmarks EX-01,EX-02,EX-03 --strict
```

## CLI Options

- `--mode`: `offline` (uses isolated `MockLLMProvider`) or `live` (`ollama`, `gemini`, `openai`)
- `--provider`: `mock`, `ollama`, `gemini`, or `openai`
- `--model`: Model identifier (e.g. `qwen3.5:4b`, `gemini-2.5-flash`)
- `--base-url`: Optional running API base URL (e.g. `http://127.0.0.1:8000` or `http://localhost:80`); when omitted, launches an isolated in-process FastAPI instance with temporary SQLite/uploads
- `--ollama-url`: Ollama host URL for live in-process evaluation (default `http://127.0.0.1:11434`)
- `--benchmarks`: Comma-separated list of benchmark IDs (e.g. `EX-01,EX-02`)
- `--category`: `all`, `assignment`, `analytical`, `security`, or `infrastructure`
- `--repeat`: Number of repetitions per run (`>= 1`)
- `--timeout`: Request timeout in seconds
- `--output-dir`: Output directory for sanitized JSON, CSV, and Markdown reports (default `eval/results`)
- `--strict`: Exit with code `1` if any selected benchmark fails strict end-to-end checks
