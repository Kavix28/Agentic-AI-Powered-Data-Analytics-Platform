"""SQLGlot AST-based read-only SQL validator for DuckDB analytical queries."""

from __future__ import annotations

from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

from app.core.exceptions import AppError

# Strict allowlist of analytical SQL function names (normalized upper-case).
# Unrecognized functions and table functions are rejected by default.
ALLOWED_SQL_FUNCTIONS: frozenset[str] = frozenset(
    {
        # Aggregates
        "COUNT",
        "SUM",
        "AVG",
        "MIN",
        "MAX",
        "MEDIAN",
        "QUANTILE_CONT",
        "STDDEV",
        "STDDEV_SAMP",
        "STDDEV_POP",
        "VARIANCE",
        "VAR_SAMP",
        "VAR_POP",
        "ARG_MIN",
        "ARG_MAX",
        # Math & null handling
        "ABS",
        "ROUND",
        "CEIL",
        "FLOOR",
        "POWER",
        "POW",
        "SQRT",
        "LOG",
        "LN",
        "COALESCE",
        "NULLIF",
        "IFNULL",
        "GREATEST",
        "LEAST",
        "CAST",
        "TRY_CAST",
        "CASE",
        "IF",
        # Strings
        "LOWER",
        "UPPER",
        "TRIM",
        "LTRIM",
        "RTRIM",
        "LENGTH",
        "CHAR_LENGTH",
        "SUBSTRING",
        "SUBSTR",
        "CONCAT",
        "REPLACE",
        "SPLIT_PART",
        # Date & time
        "DATE_TRUNC",
        "TIMESTAMP_TRUNC",
        "DATE_PART",
        "EXTRACT",
        "STRFTIME",
        "TIME_TO_STR",
        "STRPTIME",
        "STR_TO_TIME",
        "STR_TO_DATE",
        "DATE_DIFF",
        "DATEDIFF",
        "DATE_ADD",
        "DATE_SUB",
        "MAKE_DATE",
        "YEAR",
        "MONTH",
        "DAY",
        "QUARTER",
        "DAYOFWEEK",
        # Window
        "ROW_NUMBER",
        "RANK",
        "DENSE_RANK",
        "LAG",
        "LEAD",
        "FIRST_VALUE",
        "LAST_VALUE",
        "NTILE",
    }
)

# Explicit allowlist of non-function AST node types permitted inside read-only queries.
ALLOWED_AST_NON_FUNC_TYPES: tuple[type[exp.Expression], ...] = (
    exp.Select,
    exp.Union,
    exp.Intersect,
    exp.Except,
    exp.With,
    exp.CTE,
    exp.Subquery,
    exp.From,
    exp.Join,
    exp.Where,
    exp.Group,
    exp.Having,
    exp.Qualify,
    exp.Order,
    exp.Ordered,
    exp.Limit,
    exp.Offset,
    exp.Distinct,
    exp.Table,
    exp.TableAlias,
    exp.Column,
    exp.Alias,
    exp.Identifier,
    exp.Star,
    exp.Literal,
    exp.Boolean,
    exp.Null,
    exp.Tuple,
    exp.In,
    exp.Between,
    exp.Like,
    exp.ILike,
    exp.Is,
    exp.Not,
    exp.Neg,
    exp.Paren,
    exp.And,
    exp.Or,
    exp.EQ,
    exp.NEQ,
    exp.LT,
    exp.LTE,
    exp.GT,
    exp.GTE,
    exp.Add,
    exp.Sub,
    exp.Mul,
    exp.Div,
    exp.IntDiv,
    exp.Mod,
    exp.DPipe,
    exp.DataType,
    exp.DataTypeParam,
    exp.Var,
    exp.Window,
    exp.WindowSpec,
    exp.Partition,
    exp.Interval,
    exp.CurrentDate,
    exp.CurrentTimestamp,
    exp.Exists,
)

# Explicitly forbid table-valued / I/O / metadata functions even if encountered in unexpected positions
BLOCKED_FUNCTION_PREFIXES = ("READ_", "DUCKDB_", "SQLITE_", "PRAGMA_", "PG_", "HTTP_")
BLOCKED_FUNCTION_NAMES = frozenset(
    {
        "GLOB",
        "GETENV",
        "CURRENT_SETTING",
        "QUERY",
        "QUERY_TABLE",
        "SYSTEM",
        "EXEC",
        "EVAL",
        "COPY",
        "ATTACH",
        "INSTALL",
        "LOAD",
    }
)

MAX_AST_NODES = 300
MAX_AST_DEPTH = 18
MAX_JOINS = 5


@dataclass(frozen=True, slots=True)
class ValidatedSQLResult:
    """Result of SQLGlot AST validation and normalization."""

    valid: bool
    normalized_sql: str | None = None
    referenced_tables: list[str] = field(default_factory=list)
    applied_limit: int | None = None
    warnings: list[str] = field(default_factory=list)
    error: str | None = None


def _ast_depth(node: exp.Expression, depth: int = 1) -> int:
    max_d = depth
    for child in node.iter_expressions():
        max_d = max(max_d, _ast_depth(child, depth + 1))
    return max_d


def _check_function_allowed(node: exp.Func) -> str | None:
    if isinstance(node, exp.Anonymous):
        fn_name = (node.name or "").strip().upper()
    else:
        fn_name = (node.sql_name() or "").strip().upper()

    if not fn_name:
        return "Unnamed SQL function call is not permitted."
    if fn_name in BLOCKED_FUNCTION_NAMES or fn_name.startswith(BLOCKED_FUNCTION_PREFIXES):
        return f"Disallowed SQL function '{fn_name}'."
    if fn_name not in ALLOWED_SQL_FUNCTIONS:
        return f"Unsupported SQL function '{fn_name}' is not in the analytical allowlist."
    return None


def _validate_scope_tables(
    node: exp.Expression,
    *,
    authorized_tables: set[str],
    visible_ctes: set[str],
    referenced_real_tables: set[str],
) -> None:
    """Recursively validate every table reference with lexical CTE scope checking."""
    if isinstance(node, (exp.Select, exp.Union)):
        local_ctes = set(visible_ctes)
        with_clause = node.args.get("with_")
        if isinstance(with_clause, exp.With):
            if with_clause.args.get("recursive"):
                raise AppError(
                    status_code=400,
                    code="SQL_VALIDATION_FAILED",
                    message="Recursive CTEs (WITH RECURSIVE) are not permitted.",
                )
            for cte in with_clause.expressions:
                cte_query = cte.this
                if isinstance(cte_query, exp.Expression):
                    _validate_scope_tables(
                        cte_query,
                        authorized_tables=authorized_tables,
                        visible_ctes=local_ctes,
                        referenced_real_tables=referenced_real_tables,
                    )
                cte_name = cte.alias_or_name.strip().lower()
                if cte_name:
                    local_ctes.add(cte_name)

        for key, child in node.args.items():
            if key == "with_":
                continue
            children = child if isinstance(child, list) else [child]
            for item in children:
                if isinstance(item, exp.Expression):
                    _validate_scope_tables(
                        item,
                        authorized_tables=authorized_tables,
                        visible_ctes=local_ctes,
                        referenced_real_tables=referenced_real_tables,
                    )
        return

    if isinstance(node, exp.Table):
        if not isinstance(node.this, exp.Identifier):
            raise AppError(
                status_code=400,
                code="SQL_VALIDATION_FAILED",
                message="Table functions and dynamic table expressions are forbidden.",
            )
        if node.db or node.catalog:
            raise AppError(
                status_code=400,
                code="SQL_VALIDATION_FAILED",
                message="Cross-schema or catalog-qualified table references are forbidden.",
            )
        table_name = node.name.strip().lower()
        if table_name not in authorized_tables and table_name not in visible_ctes:
            raise AppError(
                status_code=400,
                code="SQL_VALIDATION_FAILED",
                message=f"Table '{table_name}' does not exist in the active session.",
                details={"unauthorized_table": table_name},
            )
        if table_name in authorized_tables and table_name not in visible_ctes:
            referenced_real_tables.add(table_name)
        return

    for child in node.iter_expressions():
        _validate_scope_tables(
            child,
            authorized_tables=authorized_tables,
            visible_ctes=visible_ctes,
            referenced_real_tables=referenced_real_tables,
        )


def validate_readonly_sql(
    sql: str,
    *,
    authorized_tables: set[str],
    max_query_rows: int = 1000,
) -> ValidatedSQLResult:
    """Parse, validate against AST/function/table allowlists, and bound a DuckDB query."""
    stripped = sql.strip()
    if not stripped:
        raise AppError(status_code=400, code="SQL_VALIDATION_FAILED", message="SQL query cannot be empty.")

    try:
        parsed = sqlglot.parse(stripped, read="duckdb")
    except ParseError as exc:
        raise AppError(
            status_code=400,
            code="SQL_VALIDATION_FAILED",
            message=f"Invalid SQL syntax: {exc}",
        ) from exc

    statements = [stmt for stmt in parsed if stmt is not None]
    if len(statements) != 1:
        raise AppError(
            status_code=400,
            code="SQL_VALIDATION_FAILED",
            message=f"Exactly one SQL statement is required (found {len(statements)}).",
        )

    tree = statements[0]
    if not isinstance(tree, (exp.Select, exp.Union)):
        raise AppError(
            status_code=400,
            code="SQL_VALIDATION_FAILED",
            message=(f"Only read-only SELECT queries are allowed (received '{type(tree).__name__}')."),
        )

    all_nodes = list(tree.walk())
    if len(all_nodes) > MAX_AST_NODES:
        raise AppError(
            status_code=400,
            code="SQL_VALIDATION_FAILED",
            message=f"Query exceeds maximum AST complexity ({len(all_nodes)} > {MAX_AST_NODES} nodes).",
        )
    depth = _ast_depth(tree)
    if depth > MAX_AST_DEPTH:
        raise AppError(
            status_code=400,
            code="SQL_VALIDATION_FAILED",
            message=f"Query exceeds maximum nesting depth ({depth} > {MAX_AST_DEPTH}).",
        )

    joins = list(tree.find_all(exp.Join))
    if len(joins) > MAX_JOINS:
        raise AppError(
            status_code=400,
            code="SQL_VALIDATION_FAILED",
            message=f"Query exceeds maximum allowed JOIN count ({len(joins)} > {MAX_JOINS}).",
        )

    for node in all_nodes:
        if isinstance(node, exp.Func):
            err = _check_function_allowed(node)
            if err:
                raise AppError(status_code=400, code="SQL_VALIDATION_FAILED", message=err)
            continue

        if not isinstance(node, ALLOWED_AST_NON_FUNC_TYPES):
            raise AppError(
                status_code=400,
                code="SQL_VALIDATION_FAILED",
                message=f"Unsupported or disallowed SQL construct '{type(node).__name__}'.",
            )

    # Validate explicit join conditions to prevent Cartesian cross-join explosions
    for join in joins:
        kind = (join.kind or "").strip().upper()
        method = (join.method or "").strip().upper()
        if kind == "CROSS" or method == "NATURAL":
            raise AppError(
                status_code=400,
                code="SQL_VALIDATION_FAILED",
                message="CROSS JOIN and NATURAL JOIN are blocked to prevent unbounded row multiplication.",
            )
        on_expr = join.args.get("on")
        using_expr = join.args.get("using")
        if on_expr is None and not using_expr:
            raise AppError(
                status_code=400,
                code="SQL_VALIDATION_FAILED",
                message=(
                    "Implicit comma/cross joins are blocked; use an explicit JOIN ... ON or USING clause."
                ),
            )
        if on_expr is not None and not list(on_expr.find_all(exp.Column)):
            raise AppError(
                status_code=400,
                code="SQL_VALIDATION_FAILED",
                message=(
                    "JOIN ON clause must reference at least one column condition "
                    "(tautological joins blocked)."
                ),
            )

    normalized_allowed = {t.strip().lower() for t in authorized_tables}
    referenced_real_tables: set[str] = set()
    _validate_scope_tables(
        tree,
        authorized_tables=normalized_allowed,
        visible_ctes=set(),
        referenced_real_tables=referenced_real_tables,
    )

    warnings: list[str] = []
    applied_limit = max_query_rows
    existing_limit = tree.args.get("limit")
    if isinstance(existing_limit, exp.Limit) and isinstance(existing_limit.expression, exp.Literal):
        try:
            requested_limit = int(existing_limit.expression.name)
            if 0 < requested_limit <= max_query_rows:
                applied_limit = requested_limit
            else:
                tree = tree.limit(max_query_rows)
                warnings.append(f"Requested LIMIT {requested_limit} capped to maximum {max_query_rows} rows.")
        except ValueError:
            tree = tree.limit(max_query_rows)
            warnings.append(f"Non-integer LIMIT replaced with maximum {max_query_rows} rows.")
    else:
        tree = tree.limit(max_query_rows)
        if existing_limit is not None:
            warnings.append(f"Non-literal LIMIT replaced with maximum {max_query_rows} rows.")

    normalized_sql = tree.sql(dialect="duckdb")
    return ValidatedSQLResult(
        valid=True,
        normalized_sql=normalized_sql,
        referenced_tables=sorted(referenced_real_tables),
        applied_limit=applied_limit,
        warnings=warnings,
    )
