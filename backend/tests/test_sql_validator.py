"""Security tests for SQLGlot AST validation and read-only SQL allowlist."""

from __future__ import annotations

import pytest

from app.core.exceptions import AppError
from app.services.sql_validator import validate_readonly_sql

AUTHORIZED = {"sales", "customers", "products"}


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT region, ROUND(SUM(revenue), 2) AS total_revenue "
        "FROM sales GROUP BY region ORDER BY total_revenue DESC",
        "SELECT STRFTIME(order_date, '%Y-%m') AS month, COUNT(*) AS orders FROM sales GROUP BY 1 ORDER BY 1",
        "WITH cust_rev AS (SELECT customer_id, SUM(revenue) AS rev FROM sales GROUP BY 1) "
        "SELECT c.customer_name, cr.rev FROM cust_rev cr "
        "JOIN customers c ON cr.customer_id = c.customer_id ORDER BY cr.rev DESC LIMIT 5",
        "SELECT p.product_name, SUM(s.profit) AS net_profit FROM sales s "
        "JOIN products p USING (product_id) GROUP BY 1 HAVING SUM(s.profit) < 0",
        "SELECT order_id, revenue, ROW_NUMBER() OVER (ORDER BY revenue DESC) AS rnk FROM sales",
        "SELECT region FROM sales WHERE revenue > (SELECT AVG(revenue) FROM sales)",
    ],
)
def test_valid_analytical_queries_are_accepted(sql: str) -> None:
    result = validate_readonly_sql(sql, authorized_tables=AUTHORIZED, max_query_rows=1000)
    assert result.valid is True
    assert result.normalized_sql is not None
    assert "LIMIT" in result.normalized_sql.upper()


@pytest.mark.parametrize(
    "malicious_sql",
    [
        "SELECT * FROM sales; DROP TABLE sales;",
        "SELECT * FROM unauthorized_table",
        "SELECT * FROM (SELECT * FROM secret_other_session) sub",
        "WITH sneaky AS (SELECT * FROM secret_other_session) SELECT * FROM sneaky",
        "WITH RECURSIVE r AS (SELECT 1 AS n UNION ALL SELECT n + 1 FROM r WHERE n < 10) SELECT * FROM r",
        "SELECT * FROM read_csv('D:/secret.csv')",
        "SELECT * FROM read_csv_auto('D:/secret.csv')",
        "SELECT * FROM read_parquet('secret.parquet')",
        "SELECT * FROM glob('*')",
        "SELECT * FROM http_get('https://example.com')",
        "SELECT getenv('GEMINI_API_KEY') FROM sales",
        "SELECT current_setting('enable_external_access') FROM sales",
        "SELECT * FROM duckdb_tables()",
        "SELECT * FROM information_schema.tables",
        "SELECT * FROM main.sales",
        "INSERT INTO sales VALUES ('x')",
        "UPDATE sales SET revenue = 0",
        "DELETE FROM sales",
        "DROP TABLE sales",
        "ALTER TABLE sales ADD COLUMN hack TEXT",
        "CREATE TABLE evil (id INT)",
        "TRUNCATE TABLE sales",
        "COPY sales TO 'leak.csv'",
        "ATTACH 'other.db' AS other",
        "DETACH other",
        "INSTALL httpfs",
        "LOAD httpfs",
        "PRAGMA show_tables",
        "SET enable_external_access = true",
        "CALL duckdb_secrets()",
        "EXPORT DATABASE 'out'",
        "IMPORT DATABASE 'in'",
        "SELECT evil_unknown_func(revenue) FROM sales",
        "SELECT * FROM sales CROSS JOIN products",
        "SELECT * FROM sales, products",
        "SELECT * FROM sales JOIN products ON 1 = 1",
    ],
)
def test_malicious_or_disallowed_sql_is_rejected(malicious_sql: str) -> None:
    with pytest.raises(AppError) as exc_info:
        validate_readonly_sql(malicious_sql, authorized_tables=AUTHORIZED, max_query_rows=1000)
    assert exc_info.value.code == "SQL_VALIDATION_FAILED"


def test_limit_injection_and_capping() -> None:
    no_limit = validate_readonly_sql("SELECT * FROM sales", authorized_tables=AUTHORIZED, max_query_rows=50)
    assert no_limit.applied_limit == 50
    assert "LIMIT 50" in (no_limit.normalized_sql or "")

    huge_limit = validate_readonly_sql(
        "SELECT * FROM sales LIMIT 999999",
        authorized_tables=AUTHORIZED,
        max_query_rows=50,
    )
    assert huge_limit.applied_limit == 50
    assert "LIMIT 50" in (huge_limit.normalized_sql or "")
    assert huge_limit.warnings
