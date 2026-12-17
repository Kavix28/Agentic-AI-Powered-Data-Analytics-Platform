"""Reference Pandas code generator derived deterministically from validated DuckDB SQL."""

from __future__ import annotations

from dataclasses import dataclass

import sqlglot
from sqlglot import exp


@dataclass(frozen=True, slots=True)
class PandasReferenceResult:
    """Display-only Pandas reference snippet or explicit fallback explanation."""

    code: str | None
    note: str


def _unquote_col(expr: exp.Expression) -> str | None:
    if isinstance(expr, exp.Column):
        return expr.name
    return None


def _render_simple_filter(node: exp.Expression) -> str | None:
    if isinstance(node, exp.Paren):
        inner = _render_simple_filter(node.this)
        return f"({inner})" if inner else None
    if isinstance(node, (exp.And, exp.Or)):
        left = _render_simple_filter(node.left)
        right = _render_simple_filter(node.right)
        op = "&" if isinstance(node, exp.And) else "|"
        return f"({left}) {op} ({right})" if left and right else None

    cmp_ops = {
        exp.EQ: "==",
        exp.NEQ: "!=",
        exp.GT: ">",
        exp.GTE: ">=",
        exp.LT: "<",
        exp.LTE: "<=",
    }
    for cls, py_op in cmp_ops.items():
        if isinstance(node, cls):
            col = _unquote_col(node.left)
            if col and isinstance(node.right, exp.Literal):
                rhs = repr(node.right.name) if node.right.is_string else node.right.name
                return f"df[{col!r}] {py_op} {rhs}"
    return None


def generate_pandas_reference(validated_sql: str) -> PandasReferenceResult:
    """Translate supported read-only SELECT SQL into a non-executed Pandas reference snippet."""
    try:
        tree = sqlglot.parse_one(validated_sql, read="duckdb")
    except Exception:
        return PandasReferenceResult(
            code=None,
            note="Equivalent Pandas snippet unavailable; refer to the executed DuckDB SQL.",
        )

    if not isinstance(tree, exp.Select):
        return PandasReferenceResult(
            code=None,
            note="Equivalent Pandas snippet unavailable for set operations; refer to the executed SQL.",
        )

    unsupported_nodes = (
        exp.With,
        exp.Subquery,
        exp.Window,
        exp.Having,
        exp.Qualify,
        exp.Case,
        exp.Exists,
    )
    if any(isinstance(node, unsupported_nodes) for node in tree.walk()):
        return PandasReferenceResult(
            code=None,
            note=(
                "Equivalent single-chain Pandas reference unavailable for CTEs, subqueries, "
                "HAVING, CASE, or window functions; refer to the executed DuckDB SQL."
            ),
        )

    from_clause = tree.args.get("from_")
    if not isinstance(from_clause, exp.From) or not isinstance(from_clause.this, exp.Table):
        return PandasReferenceResult(
            code=None,
            note="Equivalent Pandas snippet unavailable for this FROM clause.",
        )

    base_table = from_clause.this.name
    lines: list[str] = [
        "# Reproducibility reference only (not dynamically executed; computed securely via DuckDB SQL)",
        f"df = {base_table}.copy()",
    ]

    # Joins
    for join in tree.args.get("joins") or []:
        if not isinstance(join, exp.Join) or not isinstance(join.this, exp.Table):
            return PandasReferenceResult(
                code=None,
                note="Equivalent Pandas snippet unavailable for complex join syntax.",
            )
        right_table = join.this.name
        how = (join.side or "inner").lower()
        if how not in {"inner", "left", "right", "outer"}:
            how = "inner"
        on_expr = join.args.get("on")
        using_expr = join.args.get("using")
        if (
            isinstance(on_expr, exp.EQ)
            and isinstance(on_expr.left, exp.Column)
            and isinstance(on_expr.right, exp.Column)
        ):
            lcol, rcol = on_expr.left.name, on_expr.right.name
            if lcol == rcol:
                lines.append(f"df = df.merge({right_table}, on={lcol!r}, how={how!r})")
            else:
                lines.append(
                    f"df = df.merge({right_table}, left_on={lcol!r}, right_on={rcol!r}, how={how!r})"
                )
        elif using_expr:
            cols = [c.name for c in using_expr if isinstance(c, exp.Identifier)]
            if not cols:
                return PandasReferenceResult(
                    code=None,
                    note="Unsupported USING clause for Pandas translation.",
                )
            lines.append(f"df = df.merge({right_table}, on={cols!r}, how={how!r})")
        else:
            return PandasReferenceResult(
                code=None,
                note="Equivalent Pandas snippet unavailable for compound join conditions; refer to SQL.",
            )

    # WHERE clause
    where_clause = tree.args.get("where")
    if isinstance(where_clause, exp.Where) and where_clause.this is not None:
        cond = _render_simple_filter(where_clause.this)
        if cond is None:
            return PandasReferenceResult(
                code=None,
                note="Equivalent Pandas snippet unavailable for complex WHERE predicates; refer to SQL.",
            )
        lines.append(f"df = df[{cond}]")

    # Inspect projections for date grouping & aggregations
    group_cols: list[str] = []
    agg_specs: dict[str, tuple[str, str]] = {}
    selected_plain_cols: list[str] = []

    for proj in tree.expressions:
        alias = proj.alias_or_name if isinstance(proj, exp.Alias) else None
        inner = proj.this if isinstance(proj, exp.Alias) else proj
        if isinstance(inner, exp.Round):
            inner = inner.this

        if isinstance(inner, exp.Star):
            selected_plain_cols = ["*"]
            continue

        if isinstance(inner, (exp.TimeToStr, exp.TimestampTrunc)):
            date_col = next((c.name for c in inner.find_all(exp.Column)), None)
            if date_col:
                target_name = alias or "month"
                lines.append(
                    f"df[{target_name!r}] = pd.to_datetime(df[{date_col!r}]).dt.to_period('M').astype(str)"
                )
                group_cols.append(target_name)
                continue

        if isinstance(inner, exp.Column):
            if alias and alias != inner.name:
                lines.append(f"df[{alias!r}] = df[{inner.name!r}]")
                col_ref = alias
            else:
                col_ref = inner.name
            selected_plain_cols.append(col_ref)
            if tree.args.get("group"):
                group_cols.append(col_ref)
            continue

        agg_map = {
            exp.Sum: "sum",
            exp.Count: "count",
            exp.Avg: "mean",
            exp.Min: "min",
            exp.Max: "max",
        }
        matched_agg = False
        for agg_cls, pd_fn in agg_map.items():
            if isinstance(inner, agg_cls):
                out_name = alias or f"{pd_fn}_value"
                if isinstance(inner, exp.Count) and isinstance(inner.this, exp.Star):
                    src_col = next(iter(selected_plain_cols or group_cols), None)
                    if not src_col:
                        src_col = "df.columns[0]"
                        agg_specs[out_name] = (src_col, "size")
                    else:
                        agg_specs[out_name] = (src_col, "count")
                else:
                    src = next((c.name for c in inner.find_all(exp.Column)), None)
                    if not src:
                        return PandasReferenceResult(
                            code=None,
                            note="Equivalent Pandas snippet unavailable for expression aggregation.",
                        )
                    agg_specs[out_name] = (src, pd_fn)
                matched_agg = True
                break

        if not matched_agg:
            return PandasReferenceResult(
                code=None,
                note="Equivalent Pandas snippet unavailable for computed expressions; refer to SQL.",
            )

    if agg_specs:
        if group_cols:
            agg_args = ", ".join(
                f"{k}=({col!r}, {fn!r})" if col != "df.columns[0]" else f"{k}=(df.columns[0], {fn!r})"
                for k, (col, fn) in agg_specs.items()
            )
            lines.append(f"result = df.groupby({group_cols!r}, as_index=False).agg({agg_args})")
        else:
            agg_dict = ", ".join(f"{k!r}: df[{col!r}].{fn}()" for k, (col, fn) in agg_specs.items())
            lines.append(f"result = pd.DataFrame([{{{agg_dict}}}])")
    elif selected_plain_cols and selected_plain_cols != ["*"]:
        lines.append(f"result = df[{selected_plain_cols!r}].copy()")
    else:
        lines.append("result = df.copy()")

    if tree.args.get("distinct"):
        lines.append("result = result.drop_duplicates()")

    order = tree.args.get("order")
    if isinstance(order, exp.Order) and order.expressions:
        sort_cols: list[str] = []
        ascending_flags: list[bool] = []
        for ord_item in order.expressions:
            is_desc = bool(ord_item.args.get("desc"))
            if isinstance(ord_item.this, exp.Column):
                sort_cols.append(ord_item.this.name)
            elif isinstance(ord_item.this, exp.Literal) and ord_item.this.is_int:
                pos = int(ord_item.this.name) - 1
                all_out = group_cols + list(agg_specs.keys())
                if 0 <= pos < len(all_out):
                    sort_cols.append(all_out[pos])
            ascending_flags.append(not is_desc)
        if sort_cols and len(sort_cols) == len(ascending_flags):
            lines.append(f"result = result.sort_values(by={sort_cols!r}, ascending={ascending_flags!r})")

    limit = tree.args.get("limit")
    if isinstance(limit, exp.Limit) and isinstance(limit.expression, exp.Literal):
        lines.append(f"result = result.head({int(limit.expression.name)})")

    return PandasReferenceResult(
        code="\n".join(lines),
        note="Display-only reproducibility reference generated from the validated query structure.",
    )
