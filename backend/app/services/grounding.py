"""Strict numerical, entity-binding, comparative, ranking, percentage, and unit grounding validator."""

from __future__ import annotations

import calendar
import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from app.services.metric_resolver import MetricResolution

_ISO_DATE_RE = re.compile(r"\b\d{4}[-/]\d{2}(?:[-/]\d{2})?(?:[T ]\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?Z?)?\b")
_HYPHEN_ID_RE = re.compile(r"\b[A-Za-z]+-\d+\b")
_MONTH_NAMES = list(calendar.month_name[1:])
_MONTH_ABBRS = list(calendar.month_abbr[1:])
_MONTH_WORD_GROUP = "|".join(_MONTH_NAMES + _MONTH_ABBRS)
_TEXT_DATE_RE = re.compile(
    rf"\b(?:{_MONTH_WORD_GROUP})\s+(?:\d{{1,2}}(?:st|nd|rd|th)?,?\s+)?\d{{4}}\b",
    re.IGNORECASE,
)
_RANK_NUM_PHRASE_RE = re.compile(
    r"\b(?:top|bottom|best|worst|rank|tier|no\.?)\s+\d+\b|#\d+\b",
    re.IGNORECASE,
)
_NUM_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_-])[-+]?\$?\d[\d,]*(?:\.\d+)?%?")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")
_CLAUSE_SPLIT_RE = re.compile(
    r"\s*;\s*|,\s+(?=(?:while|whereas|although|though|however|but|yet|and)\b)|"
    r"\s+(?=(?:while|whereas)\b)|,\s+(?=(?:followed by|ahead of|behind|trailing|compared (?:to|with))\b)",
    re.IGNORECASE,
)
_RANK_TOP_RE = re.compile(
    r"(?<!second[- ])(?<!2nd[- ])(?<!third[- ])(?<!3rd[- ])\b("
    r"highest|maximum|max(?:imum)?\s+(?:value|revenue|sales|profit|total|month|period|point)|"
    r"peak(?:ed)?|best[- ]performing|top\s*1|#1|first[- ]place|leading|"
    r"(?:largest|biggest|greatest|most)\b(?!\s+(?:loss|deficit|drop|decline|decrease|"
    r"fall|dip|contraction|increase|gain|rise|growth|surge|jump|share\s+of\s+loss))"
    r")",
    re.IGNORECASE,
)
_RANK_BOTTOM_RE = re.compile(
    r"(?<!second[- ])(?<!2nd[- ])(?<!third[- ])(?<!3rd[- ])\b("
    r"lowest|minimum|min(?:imum)?\s+(?:value|revenue|sales|profit|total|month|period|point)|"
    r"trough|worst[- ]performing|worst|bottom\s*1|smallest|least|"
    r"(?:largest|biggest|highest|deepest|greatest)\s+(?:loss|deficit)|most\s+negative"
    r")\b",
    re.IGNORECASE,
)
_DELTA_INC_RE = re.compile(
    r"\b(?:largest|biggest|steepest|sharpest|highest|greatest)\s+"
    r"(?:increase|gain|rise|growth|surge|jump)\b",
    re.IGNORECASE,
)
_DELTA_DEC_RE = re.compile(
    r"\b(?:largest|biggest|steepest|sharpest|deepest|greatest|worst)\s+"
    r"(?:decline|decrease|drop|fall|dip|contraction)\b",
    re.IGNORECASE,
)
_SECOND_HIGHEST_RE = re.compile(
    r"\b(?:second[- ]highest|2nd[- ]highest|#2|runner[- ]up|second[- ]largest|second[- ]best)\b",
    re.IGNORECASE,
)
_SECOND_LOWEST_RE = re.compile(
    r"\b(?:second[- ]lowest|2nd[- ]lowest|second[- ]smallest|second[- ]worst)\b",
    re.IGNORECASE,
)
_TOP_N_RE = re.compile(r"\btop\s+(\d{1,2})\b", re.IGNORECASE)
_BOTTOM_N_RE = re.compile(r"\bbottom\s+(\d{1,2})\b", re.IGNORECASE)
_POSITIVE_COMPARE_RE = re.compile(
    r"^(?P<lhs>.+?)\b(?:outperformed|exceeded|surpassed|higher than|greater than|more than|"
    r"more \w+ than|larger than)\b(?P<rhs>.+)$",
    re.IGNORECASE,
)
_NEGATIVE_COMPARE_RE = re.compile(
    r"^(?P<lhs>.+?)\b(?:underperformed|lagged behind|lower than|less than|fewer than|"
    r"smaller than|trailed)\b(?P<rhs>.+)$",
    re.IGNORECASE,
)
_TRUNCATED_SCOPE_OK_RE = re.compile(
    r"\b(?:returned|displayed|shown|listed|sampled?|subset|truncated|among these|within these)\b",
    re.IGNORECASE,
)
_TRUNCATED_GLOBAL_RE = re.compile(
    r"\b(?:all[- ]time|overall|all\s+records|entire\s+dataset|"
    r"across\s+all|complete\s+total|full\s+dataset)\b",
    re.IGNORECASE,
)
_NEGATIVE_WORDS_RE = re.compile(
    r"\b(?:negative|loss|deficit|minus|below\s+zero|underperform|decline|decrease|drop)\b|-",
    re.IGNORECASE,
)

_CURRENCY_HINT_COLS = ("revenue", "sales", "profit", "cost", "price", "amount", "income", "spend", "budget")
_NON_ADDITIVE_HINTS = ("id", "year", "month", "day", "rank", "index", "code")
_TEMPORAL_COL_HINTS = ("month", "date", "period", "week", "quarter", "year", "time", "day")


@dataclass(frozen=True, slots=True)
class GroundingAuditResult:
    """Result of sentence-level grounding validation over LLM prose."""

    passed: bool
    warnings: list[str] = field(default_factory=list)
    flagged_tokens: list[str] = field(default_factory=list)
    violation_codes: list[str] = field(default_factory=list)
    should_replace_narrative: bool = False


@dataclass(frozen=True, slots=True)
class PeriodTransition:
    """Observed transition between two chronologically ordered periods."""

    prev_idx: int
    curr_idx: int
    prev_label: str
    curr_label: str
    delta: float
    pct: float | None


@dataclass(frozen=True, slots=True)
class MeasureExtrema:
    """Deterministic extrema, chronological endpoints, and period transitions for one column."""

    column: str
    max_val: float
    min_val: float
    max_indices: frozenset[int]
    min_indices: frozenset[int]
    values_by_row: dict[int, float]
    first_idx: int | None = None
    last_idx: int | None = None
    overall_delta: float | None = None
    overall_pct: float | None = None
    largest_increase: PeriodTransition | None = None
    largest_decrease: PeriodTransition | None = None


@dataclass(frozen=True, slots=True)
class VerifiedTableSummary:
    """Deterministic structural and chronological facts extracted from verified rows."""

    numeric_cols: list[str]
    temporal_col: str | None
    chronological_indices: list[int]
    missing_month_gaps: int
    extrema: dict[str, MeasureExtrema]


def _clean_num_str(raw: str) -> str:
    return raw.strip().replace("$", "").rstrip("%").replace(",", "").lstrip("+")


def _sanitize_prose_for_numbers(text: str) -> str:
    step1 = _ISO_DATE_RE.sub(" ", text)
    step2 = _TEXT_DATE_RE.sub(" ", step1)
    step3 = _HYPHEN_ID_RE.sub(" ", step2)
    return _RANK_NUM_PHRASE_RE.sub(" ", step3)


def _extract_numeric_tokens(text: str) -> list[tuple[str, float | None, bool, bool]]:
    """Return (raw_token, float_val, is_currency, is_percent) for metric numbers in prose."""
    sanitized = _sanitize_prose_for_numbers(text)
    out: list[tuple[str, float | None, bool, bool]] = []
    for m in _NUM_TOKEN_RE.finditer(sanitized):
        raw = m.group(0)
        is_currency = "$" in raw
        is_percent = raw.endswith("%")
        if m.start() > 0 and sanitized[m.start() - 1] == "-" and not raw.startswith("-"):
            raw = "-" + raw
        cleaned = _clean_num_str(raw)
        try:
            fval = float(cleaned)
        except ValueError:
            fval = None
        out.append((raw, fval, is_currency, is_percent))
    return out


def _parse_date_like(value: Any) -> tuple[date, str] | None:
    """Parse YYYY-MM, YYYY-MM-DD, YYYY/MM[/DD], or Month YYYY into (date, granularity)."""
    if isinstance(value, datetime):
        return value.date(), "day"
    if isinstance(value, date):
        return value, "day"
    if not isinstance(value, str):
        return None
    txt = value.strip()
    if not txt:
        return None

    m_ym = re.fullmatch(r"(\d{4})[-/](\d{2})", txt)
    if m_ym:
        yr, mo = int(m_ym.group(1)), int(m_ym.group(2))
        if 1900 <= yr <= 2100 and 1 <= mo <= 12:
            return date(yr, mo, 1), "month"

    m_ymd = re.match(r"^(\d{4})[-/](\d{2})[-/](\d{2})(?:[T ]\d{2}:\d{2}|$)", txt)
    if m_ymd:
        yr, mo, dy = int(m_ymd.group(1)), int(m_ymd.group(2)), int(m_ymd.group(3))
        try:
            return date(yr, mo, dy), "day"
        except ValueError:
            return None

    for fmt in ("%B %Y", "%b %Y"):
        try:
            parsed = datetime.strptime(txt, fmt).date()
            return date(parsed.year, parsed.month, 1), "month"
        except ValueError:
            continue
    return None


def _detect_temporal_column(rows: list[dict[str, Any]]) -> tuple[str | None, list[int], int]:
    """Identify primary chronological date/month column and compute sorted row indices + month gaps."""
    if len(rows) < 2:
        return None, list(range(len(rows))), 0

    candidates: list[tuple[int, str, dict[int, tuple[date, str]]]] = []
    cols = list(rows[0].keys())
    for col in cols:
        parsed_map: dict[int, tuple[date, str]] = {}
        for idx, row in enumerate(rows):
            dt_info = _parse_date_like(row.get(col))
            if dt_info is not None:
                parsed_map[idx] = dt_info
        distinct_dates = {v[0] for v in parsed_map.values()}
        if len(parsed_map) >= max(2, int(len(rows) * 0.6)) and len(distinct_dates) >= 2:
            name_bonus = 2 if any(h in col.lower() for h in _TEMPORAL_COL_HINTS) else 0
            candidates.append((name_bonus + len(parsed_map), col, parsed_map))

    if not candidates:
        return None, list(range(len(rows))), 0

    candidates.sort(key=lambda item: item[0], reverse=True)
    _, best_col, best_map = candidates[0]
    ordered = sorted(
        range(len(rows)),
        key=lambda i: (0, best_map[i][0], i) if i in best_map else (1, date.max, i),
    )

    gaps = 0
    month_dates = [best_map[i][0] for i in ordered if i in best_map and best_map[i][1] == "month"]
    if len(month_dates) >= 2 and len(month_dates) == len(best_map):
        for i in range(1, len(month_dates)):
            prev_d, curr_d = month_dates[i - 1], month_dates[i]
            diff_m = (curr_d.year - prev_d.year) * 12 + (curr_d.month - prev_d.month)
            if diff_m > 1:
                gaps += diff_m - 1
    else:
        day_dates = [best_map[i][0] for i in ordered if i in best_map]
        distinct_ym = sorted({(d.year, d.month) for d in day_dates})
        if len(distinct_ym) == len(day_dates) and len(distinct_ym) >= 2:
            for i in range(1, len(distinct_ym)):
                p_y, p_m = distinct_ym[i - 1]
                c_y, c_m = distinct_ym[i]
                diff_m = (c_y - p_y) * 12 + (c_m - p_m)
                if diff_m > 1:
                    gaps += diff_m - 1

    return best_col, ordered, gaps


def _row_period_label(row: dict[str, Any], temporal_col: str | None) -> str:
    if temporal_col and row.get(temporal_col) is not None:
        return str(row[temporal_col])
    for val in row.values():
        if isinstance(val, str) and val.strip():
            return val.strip()
    return "row"


def compute_verified_table_summary(
    rows: list[dict[str, Any]],
    *,
    columns: list[str] | None = None,
) -> VerifiedTableSummary:
    """Compute exact deterministic extrema and chronological statistics from verified rows."""
    if not rows:
        return VerifiedTableSummary(
            numeric_cols=[],
            temporal_col=None,
            chronological_indices=[],
            missing_month_gaps=0,
            extrema={},
        )

    candidate_keys = list(columns or rows[0].keys())
    numeric_cols: list[str] = []
    for col in candidate_keys:
        if any(
            isinstance(r.get(col), (int, float))
            and not isinstance(r.get(col), bool)
            and math.isfinite(float(r[col]))
            for r in rows
        ):
            numeric_cols.append(col)

    temporal_col, chrono_order, gaps = _detect_temporal_column(rows)
    extrema: dict[str, MeasureExtrema] = {}

    for col in numeric_cols:
        vals_map: dict[int, float] = {}
        for idx, row in enumerate(rows):
            raw = row.get(col)
            if isinstance(raw, (int, float)) and not isinstance(raw, bool):
                fval = float(raw)
                if math.isfinite(fval):
                    vals_map[idx] = fval
        if not vals_map:
            continue

        max_v = max(vals_map.values())
        min_v = min(vals_map.values())
        max_idx = frozenset(i for i, v in vals_map.items() if math.isclose(v, max_v, abs_tol=1e-6))
        min_idx = frozenset(i for i, v in vals_map.items() if math.isclose(v, min_v, abs_tol=1e-6))

        ordered_finite = [i for i in chrono_order if i in vals_map]
        first_idx = ordered_finite[0] if ordered_finite else None
        last_idx = ordered_finite[-1] if ordered_finite else None
        overall_delta: float | None = None
        overall_pct: float | None = None
        if temporal_col and first_idx is not None and last_idx is not None and first_idx != last_idx:
            fv, lv = vals_map[first_idx], vals_map[last_idx]
            overall_delta = lv - fv
            if fv != 0:
                overall_pct = (overall_delta / abs(fv)) * 100.0

        largest_inc: PeriodTransition | None = None
        largest_dec: PeriodTransition | None = None
        if temporal_col and len(ordered_finite) >= 2:
            for j in range(1, len(ordered_finite)):
                p_i = ordered_finite[j - 1]
                c_i = ordered_finite[j]
                p_v, c_v = vals_map[p_i], vals_map[c_i]
                delta = c_v - p_v
                pct = ((delta / abs(p_v)) * 100.0) if p_v != 0 else None
                tr = PeriodTransition(
                    prev_idx=p_i,
                    curr_idx=c_i,
                    prev_label=_row_period_label(rows[p_i], temporal_col),
                    curr_label=_row_period_label(rows[c_i], temporal_col),
                    delta=delta,
                    pct=pct,
                )
                if delta > 0 and (largest_inc is None or delta > largest_inc.delta):
                    largest_inc = tr
                if delta < 0 and (largest_dec is None or delta < largest_dec.delta):
                    largest_dec = tr

        extrema[col] = MeasureExtrema(
            column=col,
            max_val=max_v,
            min_val=min_v,
            max_indices=max_idx,
            min_indices=min_idx,
            values_by_row=vals_map,
            first_idx=first_idx,
            last_idx=last_idx,
            overall_delta=overall_delta,
            overall_pct=overall_pct,
            largest_increase=largest_inc,
            largest_decrease=largest_dec,
        )

    return VerifiedTableSummary(
        numeric_cols=numeric_cols,
        temporal_col=temporal_col,
        chronological_indices=chrono_order,
        missing_month_gaps=gaps,
        extrema=extrema,
    )


def _collect_allowed_values(payload: Any, acc: set[str], float_acc: set[float]) -> None:
    if isinstance(payload, bool) or payload is None:
        return
    if isinstance(payload, (int, float)):
        fval = float(payload)
        if not math.isfinite(fval):
            return
        float_acc.add(round(fval, 4))
        acc.add(str(payload))
        acc.add(f"{fval:.2f}")
        acc.add(f"{fval:,.2f}")
        acc.add(f"{fval:.1f}")
        if fval.is_integer():
            acc.add(str(int(payload)))
            acc.add(f"{int(payload):,}")
        return
    if isinstance(payload, dict):
        for v in payload.values():
            _collect_allowed_values(v, acc, float_acc)
    elif isinstance(payload, list):
        for item in payload:
            _collect_allowed_values(item, acc, float_acc)
    elif isinstance(payload, str):
        for raw, fval, _, _ in _extract_numeric_tokens(payload):
            acc.add(_clean_num_str(raw))
            if fval is not None:
                float_acc.add(round(fval, 4))


def _derive_percentages_and_totals(
    rows: list[dict[str, Any]],
    summary: VerifiedTableSummary,
) -> tuple[set[float], set[float]]:
    """Compute column totals, row percentage shares, and chronological PoP / overall deltas."""
    derived_totals: set[float] = set()
    derived_pcts: set[float] = set()
    if not rows:
        return derived_totals, derived_pcts

    for ex in summary.extrema.values():
        ordered_vals = [ex.values_by_row[i] for i in summary.chronological_indices if i in ex.values_by_row]
        if not ordered_vals:
            continue
        col_sum = sum(ordered_vals)
        derived_totals.add(round(col_sum, 2))
        derived_totals.add(round(col_sum / len(ordered_vals), 2))
        if col_sum > 0 and all(v >= 0 for v in ordered_vals):
            for v in ordered_vals:
                pct = (v / col_sum) * 100.0
                derived_pcts.add(round(pct, 1))
                derived_pcts.add(round(pct, 2))
                derived_pcts.add(round(pct, 0))
        # Consecutive chronological deltas & percentages
        for i in range(1, len(ordered_vals)):
            prev_v = ordered_vals[i - 1]
            curr_v = ordered_vals[i]
            delta = curr_v - prev_v
            derived_totals.add(round(delta, 2))
            derived_totals.add(round(abs(delta), 2))
            if prev_v != 0:
                chg = (delta / abs(prev_v)) * 100.0
                derived_pcts.add(round(chg, 1))
                derived_pcts.add(round(chg, 2))
                derived_pcts.add(round(abs(chg), 1))
                derived_pcts.add(round(abs(chg), 2))
        # First-to-last overall chronological change (when temporal column exists)
        if ex.overall_delta is not None:
            derived_totals.add(round(ex.overall_delta, 2))
            derived_totals.add(round(abs(ex.overall_delta), 2))
        if ex.overall_pct is not None:
            derived_pcts.add(round(ex.overall_pct, 1))
            derived_pcts.add(round(ex.overall_pct, 2))
            derived_pcts.add(round(abs(ex.overall_pct), 1))
            derived_pcts.add(round(abs(ex.overall_pct), 2))

    return derived_totals, derived_pcts


@dataclass(frozen=True, slots=True)
class _RowEntityMatch:
    ci_aliases: tuple[str, ...]
    cs_aliases: tuple[str, ...]
    display_label: str
    nums: frozenset[float]
    col_nums: dict[str, float]


def _extract_row_bindings(rows: list[dict[str, Any]]) -> list[_RowEntityMatch]:
    """Extract row entity aliases (including temporal YYYY-MM / Month YYYY forms) and numeric maps."""
    ym_counts: dict[tuple[str, int, int], int] = {}
    month_counts: dict[tuple[str, int], int] = {}
    parsed_cells: list[dict[str, tuple[date, str]]] = []

    for row in rows:
        cell_map: dict[str, tuple[date, str]] = {}
        for col, val in row.items():
            dt_info = _parse_date_like(val)
            if dt_info is not None:
                dt, _ = dt_info
                cell_map[col] = dt_info
                ym_key = (col, dt.year, dt.month)
                ym_counts[ym_key] = ym_counts.get(ym_key, 0) + 1
                m_key = (col, dt.month)
                month_counts[m_key] = month_counts.get(m_key, 0) + 1
        parsed_cells.append(cell_map)

    bindings: list[_RowEntityMatch] = []
    for idx, row in enumerate(rows):
        ci_aliases: list[str] = []
        cs_aliases: list[str] = []
        nums: set[float] = set()
        col_nums: dict[str, float] = {}
        display_label = ""
        row_dates = parsed_cells[idx]

        for col, val in row.items():
            if col in row_dates:
                dt, gran = row_dates[col]
                raw_str = str(val).strip()
                if not display_label:
                    display_label = raw_str
                if raw_str:
                    ci_aliases.append(raw_str)
                m_full = calendar.month_name[dt.month]
                m_abbr = calendar.month_abbr[dt.month]
                if gran == "day":
                    ci_aliases.extend(
                        [
                            f"{m_full} {dt.day}, {dt.year}",
                            f"{m_abbr} {dt.day}, {dt.year}",
                            f"{m_full} {dt.day} {dt.year}",
                            f"{m_abbr} {dt.day} {dt.year}",
                        ]
                    )
                if gran == "month" or ym_counts.get((col, dt.year, dt.month), 0) == 1:
                    ci_aliases.extend(
                        [
                            f"{m_full} {dt.year}",
                            f"{m_abbr} {dt.year}",
                            f"{dt.year:04d}-{dt.month:02d}",
                            f"{dt.year:04d}/{dt.month:02d}",
                        ]
                    )
                if month_counts.get((col, dt.month), 0) == 1:
                    # 'May' is an ambiguous English modal verb, so require exact capitalized 'May'
                    if m_full == "May":
                        cs_aliases.append("May")
                    else:
                        ci_aliases.append(m_full)
                        ci_aliases.append(m_abbr)
            elif isinstance(val, str) and len(val.strip()) >= 2:
                cleaned = val.strip()
                if not _NUM_TOKEN_RE.fullmatch(cleaned):
                    if not display_label:
                        display_label = cleaned
                    ci_aliases.append(cleaned)
            elif isinstance(val, (int, float)) and not isinstance(val, bool):
                fval = float(val)
                if math.isfinite(fval):
                    nums.add(round(fval, 4))
                    col_nums[col] = fval

        bindings.append(
            _RowEntityMatch(
                ci_aliases=tuple(dict.fromkeys(ci_aliases)),
                cs_aliases=tuple(dict.fromkeys(cs_aliases)),
                display_label=display_label or f"row {idx + 1}",
                nums=frozenset(nums),
                col_nums=col_nums,
            )
        )
    return bindings


def _match_rows_in_text(text: str, bindings: list[_RowEntityMatch]) -> list[int]:
    lowered = text.lower()
    matched: list[int] = []
    for idx, b in enumerate(bindings):
        ci_hit = any(re.search(rf"(?<!\w){re.escape(al.lower())}(?!\w)", lowered) for al in b.ci_aliases)
        cs_hit = any(re.search(rf"(?<!\w){re.escape(al)}(?!\w)", text) for al in b.cs_aliases)
        if ci_hit or cs_hit:
            matched.append(idx)
    return matched


def _resolve_clause_columns(
    clause: str,
    numeric_cols: list[str],
    row_col_nums: dict[str, float] | None = None,
    tokens: list[tuple[str, float | None, bool, bool]] | None = None,
) -> list[str]:
    """Identify which numeric column(s) a clause references by column keywords or cited numbers."""
    if not numeric_cols:
        return []
    clause_lower = clause.lower()

    name_matched: list[str] = []
    for col in numeric_cols:
        parts = [
            p for p in re.split(r"[_\W]+", col.lower()) if len(p) >= 3 and p not in {"total", "avg", "sum"}
        ]
        part_hit = any(re.search(rf"\b{re.escape(p)}s?\b", clause_lower) for p in parts)
        if col.lower() in clause_lower or part_hit:
            name_matched.append(col)

    val_matched: list[str] = []
    if row_col_nums and tokens:
        cited = [fval for _, fval, _, is_pct in tokens if fval is not None and not is_pct]
        for col in numeric_cols:
            cval = row_col_nums.get(col)
            if cval is None:
                continue
            if any(abs(cval - fv) <= 0.05 or abs(abs(cval) - fv) <= 0.05 for fv in cited):
                val_matched.append(col)

    if name_matched and val_matched:
        both = [c for c in name_matched if c in val_matched]
        if both:
            return both
    if val_matched:
        return val_matched
    if name_matched:
        return name_matched
    return list(numeric_cols)


def _select_primary_measure(
    summary: VerifiedTableSummary,
    resolution: MetricResolution | None = None,
) -> str | None:
    if not summary.numeric_cols:
        return None
    if resolution and resolution.primary_columns:
        for req_col in resolution.primary_columns:
            for col in summary.numeric_cols:
                if req_col.lower() in col.lower():
                    return col
    for col in summary.numeric_cols:
        low = col.lower()
        if any(h in low for h in _CURRENCY_HINT_COLS) and not any(bad in low for bad in _NON_ADDITIVE_HINTS):
            return col
    for col in summary.numeric_cols:
        if not any(bad in col.lower() for bad in _NON_ADDITIVE_HINTS):
            return col
    return summary.numeric_cols[0]


def verify_narrative_grounding(
    *,
    texts: list[str],
    verified_payload: dict[str, Any],
    truncated: bool = False,
) -> GroundingAuditResult:
    """Validate LLM narrative numbers, entity-value bindings, comparative extrema, rankings, and signs."""
    rows: list[dict[str, Any]] = list(verified_payload.get("rows") or [])
    anomalies: list[dict[str, Any]] = list(verified_payload.get("anomalies") or [])
    quality_report = verified_payload.get("quality_report")
    profile = verified_payload.get("profile")

    summary = compute_verified_table_summary(rows)
    allowed_strs: set[str] = set()
    allowed_floats: set[float] = set()
    _collect_allowed_values(verified_payload, allowed_strs, allowed_floats)

    structural_ints: set[int] = {0, len(rows), len(anomalies)}
    if isinstance(quality_report, dict):
        structural_ints.add(len(quality_report.get("findings") or []))
        structural_ints.add(100)
    if isinstance(profile, dict):
        structural_ints.add(len(profile.get("column_profiles") or []))
        structural_ints.add(100)
    if isinstance(verified_payload.get("total_returned_rows"), int):
        structural_ints.add(int(verified_payload["total_returned_rows"]))
    for rk in range(1, min(len(rows), 10) + 1):
        structural_ints.add(rk)

    derived_totals, derived_pcts = _derive_percentages_and_totals(rows, summary)
    all_valid_floats = allowed_floats | derived_totals | {float(n) for n in structural_ints}

    bindings = _extract_row_bindings(rows)
    all_row_only_nums: set[float] = set()
    for b in bindings:
        all_row_only_nums |= b.nums

    flagged_tokens: list[str] = []
    violation_codes: list[str] = []
    warnings: list[str] = []
    has_any_data = bool(rows or anomalies or quality_report or profile)
    full_prose = " ".join(texts).strip()

    # 1. Empty-result fabrication check
    if not rows and not anomalies and not quality_report and not profile and full_prose:
        non_zero = [
            raw
            for raw, fval, _, _ in _extract_numeric_tokens(full_prose)
            if fval is not None and fval != 0.0 and not (1900 <= fval <= 2100 and fval.is_integer())
        ]
        if non_zero:
            violation_codes.append("EMPTY_RESULT_MISMATCH")
            flagged_tokens.extend(non_zero[:5])
            warnings.append(
                f"Numeric grounding check flagged claim(s) ({', '.join(non_zero[:3])}) "
                "on an empty tool result."
            )

    # 2. Truncated completeness & unqualified global extrema checks
    if truncated and _TRUNCATED_GLOBAL_RE.search(full_prose):
        violation_codes.append("TRUNCATION_MISREPRESENTATION")
        warnings.append("Truncated query output may not represent all rows in the source dataset.")

    if (
        truncated
        and has_any_data
        and not _TRUNCATED_SCOPE_OK_RE.search(full_prose)
        and (
            _RANK_TOP_RE.search(full_prose)
            or _RANK_BOTTOM_RE.search(full_prose)
            or _DELTA_INC_RE.search(full_prose)
            or _DELTA_DEC_RE.search(full_prose)
        )
    ):
        violation_codes.append("TRUNCATED_GLOBAL_EXTREMA")
        warnings.append(
            "Global extremum or ranking claim made over a truncated result subset "
            "without qualifying subset scope."
        )

    # 3. Sentence & clause-level validation
    sentences = [s.strip() for txt in texts for s in _SENTENCE_SPLIT_RE.split(txt) if s.strip()]
    for sent in sentences:
        clauses = [c.strip() for c in _CLAUSE_SPLIT_RE.split(sent) if c.strip()] or [sent]
        for clause in clauses:
            tokens = _extract_numeric_tokens(clause)
            matched_rows = _match_rows_in_text(clause, bindings)

            # 3a. Numeric token checks
            for raw, fval, _is_curr, is_pct in tokens:
                if fval is None:
                    continue
                cleaned = _clean_num_str(raw)
                if is_pct:
                    if (
                        round(fval, 2) not in allowed_floats
                        and round(fval, 1) not in allowed_floats
                        and round(fval, 2) not in derived_pcts
                        and round(fval, 1) not in derived_pcts
                        and round(fval, 0) not in derived_pcts
                    ):
                        flagged_tokens.append(raw)
                        violation_codes.append("UNSUPPORTED_PERCENTAGE")
                        warnings.append(
                            f"Unsupported percentage '{raw}' does not match verified query outputs "
                            "or table shares."
                        )
                    continue

                in_valid = (
                    cleaned in allowed_strs
                    or round(fval, 2) in {round(x, 2) for x in all_valid_floats}
                    or round(fval, 4) in all_valid_floats
                    or (fval.is_integer() and 1990 <= int(fval) <= 2036)
                )
                if not in_valid:
                    neg_hit = False
                    if (
                        fval > 0
                        and len(matched_rows) == 1
                        and has_any_data
                        and not _NEGATIVE_WORDS_RE.search(clause)
                    ):
                        r_idx = matched_rows[0]
                        for cname, cval in bindings[r_idx].col_nums.items():
                            if cval < 0 and abs(abs(fval) - abs(cval)) <= 0.05:
                                neg_hit = True
                                violation_codes.append("NEGATIVE_VALUE_SIGN_MISMATCH")
                                warnings.append(
                                    f"Negative sign omitted for '{bindings[r_idx].display_label}' "
                                    f"({cname}={cval:.2f}); cited as positive '{raw}'."
                                )
                                break
                    if neg_hit:
                        flagged_tokens.append(raw)
                        continue
                    scale_hit = any(
                        v != 0
                        and (abs(fval * 1000 - v) < max(5.0, abs(v) * 0.01) or abs(fval / 1000 - v) < 0.01)
                        for v in all_row_only_nums
                    )
                    if scale_hit:
                        violation_codes.append("UNIT_OR_SCALE_MISMATCH")
                        warnings.append(f"Potential unit/scale mismatch detected for '{raw}'.")
                    else:
                        violation_codes.append("INVENTED_NUMBER")
                        warnings.append(
                            f"Numeric grounding check flagged unverified figure(s) ({raw}) not present "
                            "verbatim in tool outputs; refer to the result table."
                        )
                    flagged_tokens.append(raw)
                    continue

                if len(matched_rows) == 1 and has_any_data:
                    r_idx = matched_rows[0]
                    row_nums = bindings[r_idx].nums
                    col_nums = bindings[r_idx].col_nums
                    rounded_row = {round(x, 2) for x in row_nums} | {round(abs(x), 2) for x in row_nums}
                    is_other_row_metric = (
                        round(fval, 2) in {round(x, 2) for x in all_row_only_nums}
                        and round(fval, 2) not in rounded_row
                        and round(fval, 2) not in derived_totals
                    )
                    if is_other_row_metric:
                        flagged_tokens.append(raw)
                        violation_codes.append("ENTITY_VALUE_MISMATCH")
                        warnings.append(
                            f"Entity-value mismatch: figure '{raw}' cited alongside "
                            f"'{bindings[r_idx].display_label}' belongs to a different record."
                        )

                    for cname, cval in col_nums.items():
                        if (
                            cval < 0
                            and abs(abs(fval) - abs(cval)) <= 0.05
                            and fval > 0
                            and not _NEGATIVE_WORDS_RE.search(clause)
                        ):
                            violation_codes.append("NEGATIVE_VALUE_SIGN_MISMATCH")
                            flagged_tokens.append(raw)
                            warnings.append(
                                f"Negative sign omitted for '{bindings[r_idx].display_label}' "
                                f"({cname}={cval:.2f}); cited as positive '{raw}'."
                            )

            # 3b. Comparative extrema & ranking checks
            if len(bindings) < 2 or not summary.numeric_cols:
                continue

            if len(matched_rows) == 1:
                r_idx = matched_rows[0]
                row_col_nums = bindings[r_idx].col_nums
                target_cols = _resolve_clause_columns(clause, summary.numeric_cols, row_col_nums, tokens)

                # Highest / Peak / Best / Max
                if _RANK_TOP_RE.search(clause) and not (
                    _SECOND_HIGHEST_RE.search(clause) or _SECOND_LOWEST_RE.search(clause)
                ):
                    valid_cols = [c for c in target_cols if c in summary.extrema]
                    if valid_cols and not any(r_idx in summary.extrema[c].max_indices for c in valid_cols):
                        best_col = valid_cols[0]
                        cur_v = row_col_nums.get(best_col)
                        violation_codes.append("INCORRECT_RANKING")
                        warnings.append(
                            f"Ranking mismatch: '{bindings[r_idx].display_label}' ({cur_v}) claimed as "
                            f"highest/peak on {best_col}, vs max {summary.extrema[best_col].max_val}."
                        )

                # Lowest / Trough / Worst / Min / Largest Loss
                if _RANK_BOTTOM_RE.search(clause) and not (
                    _SECOND_HIGHEST_RE.search(clause) or _SECOND_LOWEST_RE.search(clause)
                ):
                    valid_cols = [c for c in target_cols if c in summary.extrema]
                    if valid_cols and not any(r_idx in summary.extrema[c].min_indices for c in valid_cols):
                        best_col = valid_cols[0]
                        cur_v = row_col_nums.get(best_col)
                        violation_codes.append("INCORRECT_RANKING")
                        warnings.append(
                            f"Ranking mismatch: '{bindings[r_idx].display_label}' ({cur_v}) claimed as "
                            f"lowest/trough on {best_col}, vs min {summary.extrema[best_col].min_val}."
                        )

                # Second highest (#2 / runner-up) & second lowest
                if _SECOND_HIGHEST_RE.search(clause):
                    ok_second = False
                    for c in target_cols:
                        ex = summary.extrema.get(c)
                        if not ex or r_idx not in ex.values_by_row:
                            continue
                        strictly_higher = sum(
                            1 for v in ex.values_by_row.values() if v > ex.values_by_row[r_idx] + 1e-6
                        )
                        if strictly_higher == 1 or (strictly_higher == 0 and len(ex.max_indices) >= 2):
                            ok_second = True
                            break
                    if not ok_second:
                        violation_codes.append("INCORRECT_RANKING")
                        warnings.append(
                            f"Ranking mismatch: '{bindings[r_idx].display_label}' "
                            "is not the second-highest record."
                        )

                if _SECOND_LOWEST_RE.search(clause):
                    ok_second_low = False
                    for c in target_cols:
                        ex = summary.extrema.get(c)
                        if not ex or r_idx not in ex.values_by_row:
                            continue
                        strictly_lower = sum(
                            1 for v in ex.values_by_row.values() if v < ex.values_by_row[r_idx] - 1e-6
                        )
                        if strictly_lower == 1 or (strictly_lower == 0 and len(ex.min_indices) >= 2):
                            ok_second_low = True
                            break
                    if not ok_second_low:
                        violation_codes.append("INCORRECT_RANKING")
                        warnings.append(
                            f"Ranking mismatch: '{bindings[r_idx].display_label}' "
                            "is not the second-lowest record."
                        )

                # Largest period-over-period increase / decline
                if _DELTA_INC_RE.search(clause) and summary.temporal_col:
                    ok_inc = any(
                        (
                            summary.extrema[c].largest_increase is not None
                            and r_idx == summary.extrema[c].largest_increase.curr_idx
                        )
                        for c in target_cols
                        if c in summary.extrema
                    )
                    if not ok_inc:
                        violation_codes.append("INCORRECT_RANKING")
                        warnings.append(
                            f"Period-change mismatch: '{bindings[r_idx].display_label}' did not experience "
                            "the largest chronological increase."
                        )

                if _DELTA_DEC_RE.search(clause) and summary.temporal_col:
                    ok_dec = any(
                        (
                            summary.extrema[c].largest_decrease is not None
                            and r_idx == summary.extrema[c].largest_decrease.curr_idx
                        )
                        for c in target_cols
                        if c in summary.extrema
                    )
                    if not ok_dec:
                        violation_codes.append("INCORRECT_RANKING")
                        warnings.append(
                            f"Period-change mismatch: '{bindings[r_idx].display_label}' did not experience "
                            "the largest chronological decline."
                        )

            # Top N / Bottom N validation across matched entity(ies) in clause
            if matched_rows:
                top_m = _TOP_N_RE.search(clause)
                if top_m:
                    n_val = int(top_m.group(1))
                    if 1 <= n_val < len(bindings):
                        clause_cols = _resolve_clause_columns(clause, summary.numeric_cols)
                        for r_idx in matched_rows:
                            in_top_n = False
                            for c in clause_cols:
                                ex = summary.extrema.get(c)
                                if not ex or r_idx not in ex.values_by_row:
                                    continue
                                better = sum(
                                    1 for v in ex.values_by_row.values() if v > ex.values_by_row[r_idx] + 1e-6
                                )
                                if better < n_val:
                                    in_top_n = True
                                    break
                            if not in_top_n:
                                violation_codes.append("INCORRECT_RANKING")
                                warnings.append(
                                    f"Top-{n_val} ranking mismatch: '{bindings[r_idx].display_label}' "
                                    f"falls outside the top {n_val} records."
                                )

                bot_m = _BOTTOM_N_RE.search(clause)
                if bot_m:
                    n_val = int(bot_m.group(1))
                    if 1 <= n_val < len(bindings):
                        clause_cols = _resolve_clause_columns(clause, summary.numeric_cols)
                        for r_idx in matched_rows:
                            in_bot_n = False
                            for c in clause_cols:
                                ex = summary.extrema.get(c)
                                if not ex or r_idx not in ex.values_by_row:
                                    continue
                                worse = sum(
                                    1 for v in ex.values_by_row.values() if v < ex.values_by_row[r_idx] - 1e-6
                                )
                                if worse < n_val:
                                    in_bot_n = True
                                    break
                            if not in_bot_n:
                                violation_codes.append("INCORRECT_RANKING")
                                warnings.append(
                                    f"Bottom-{n_val} ranking mismatch: '{bindings[r_idx].display_label}' "
                                    f"falls outside the bottom {n_val} records."
                                )

            # Pairwise comparative claim inside a 2-row clause ("A higher/lower than B")
            if len(matched_rows) == 2:
                clause_cols = _resolve_clause_columns(clause, summary.numeric_cols)
                pos_cmp = _POSITIVE_COMPARE_RE.match(clause)
                neg_cmp = _NEGATIVE_COMPARE_RE.match(clause) if not pos_cmp else None
                cmp_match = pos_cmp or neg_cmp
                if cmp_match:
                    lhs_rows = _match_rows_in_text(cmp_match.group("lhs"), bindings)
                    rhs_rows = _match_rows_in_text(cmp_match.group("rhs"), bindings)
                    if len(lhs_rows) == 1 and len(rhs_rows) == 1 and lhs_rows[0] != rhs_rows[0]:
                        la, rb = lhs_rows[0], rhs_rows[0]
                        valid_pair = False
                        for c in clause_cols:
                            ex = summary.extrema.get(c)
                            if not ex or la not in ex.values_by_row or rb not in ex.values_by_row:
                                continue
                            va, vb = ex.values_by_row[la], ex.values_by_row[rb]
                            if pos_cmp and va >= vb - 1e-6:
                                valid_pair = True
                                break
                            if neg_cmp and va <= vb + 1e-6:
                                valid_pair = True
                                break
                        if not valid_pair:
                            violation_codes.append("INCORRECT_RANKING")
                            warnings.append(
                                f"Comparative claim between '{bindings[la].display_label}' and "
                                f"'{bindings[rb].display_label}' contradicts verified query values."
                            )

                # Check largest increase/decline mentioning transition pair ("Jan to Nov")
                if _DELTA_INC_RE.search(clause) and summary.temporal_col:
                    pair = set(matched_rows)
                    ok_pair = any(
                        (
                            summary.extrema[c].largest_increase is not None
                            and {
                                summary.extrema[c].largest_increase.prev_idx,
                                summary.extrema[c].largest_increase.curr_idx,
                            }
                            == pair
                        )
                        for c in clause_cols
                        if c in summary.extrema
                    )
                    if not ok_pair:
                        violation_codes.append("INCORRECT_RANKING")
                        warnings.append(
                            "Claimed period-over-period increase pair does not match the largest transition."
                        )

                if _DELTA_DEC_RE.search(clause) and summary.temporal_col:
                    pair = set(matched_rows)
                    ok_pair = any(
                        (
                            summary.extrema[c].largest_decrease is not None
                            and {
                                summary.extrema[c].largest_decrease.prev_idx,
                                summary.extrema[c].largest_decrease.curr_idx,
                            }
                            == pair
                        )
                        for c in clause_cols
                        if c in summary.extrema
                    )
                    if not ok_pair:
                        violation_codes.append("INCORRECT_RANKING")
                        warnings.append(
                            "Claimed period-over-period decline pair does not match the largest transition."
                        )

    unique_codes = list(dict.fromkeys(violation_codes))
    unique_tokens = list(dict.fromkeys(flagged_tokens))[:6]
    unique_warnings = list(dict.fromkeys(warnings))[:6]

    severe_codes = {
        "INVENTED_NUMBER",
        "ENTITY_VALUE_MISMATCH",
        "INCORRECT_RANKING",
        "UNSUPPORTED_PERCENTAGE",
        "EMPTY_RESULT_MISMATCH",
        "UNIT_OR_SCALE_MISMATCH",
        "NEGATIVE_VALUE_SIGN_MISMATCH",
        "TRUNCATED_GLOBAL_EXTREMA",
    }
    should_replace = any(c in severe_codes for c in unique_codes)
    return GroundingAuditResult(
        passed=not should_replace and not unique_warnings,
        warnings=unique_warnings,
        flagged_tokens=unique_tokens,
        violation_codes=unique_codes,
        should_replace_narrative=should_replace,
    )


def _format_cell_value(col_name: str, val: Any) -> str:
    if val is None:
        return "null"
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, (int, float)):
        cname = col_name.lower()
        is_currency = (
            any(tok in cname for tok in _CURRENCY_HINT_COLS) and "count" not in cname and "qty" not in cname
        )
        if isinstance(val, int) and not is_currency:
            return f"{val:,}"
        if is_currency:
            fval = float(val)
            return f"-${abs(fval):,.2f}" if fval < 0 else f"${fval:,.2f}"
        if isinstance(val, float):
            return f"{val:,.2f}"
        return f"{val:,}"
    return str(val)


def _format_signed_delta(col_name: str, delta: float) -> str:
    formatted = _format_cell_value(col_name, abs(delta))
    return f"+{formatted}" if delta >= 0 else f"-{formatted}"


def build_deterministic_fallback_narrative(
    *,
    question: str,
    columns: list[str],
    rows: list[dict[str, Any]],
    anomalies: list[dict[str, Any]],
    resolution: MetricResolution | None = None,
    quality_report: dict[str, Any] | None = None,
    profile: dict[str, Any] | None = None,
    truncated: bool = False,
) -> tuple[str, list[str]]:
    """Build deterministic formatted answer + insights strictly from verified tool outputs."""
    if quality_report and not rows:
        score = quality_report.get("quality_score")
        findings = quality_report.get("findings") or []
        return (
            f"Verified data quality score is {score}/100 with {len(findings)} deterministic finding(s).",
            [str(f.get("explanation", "")) for f in findings[:4] if f.get("explanation")],
        )

    if profile and not rows:
        tname = profile.get("table_name", "dataset")
        rcnt = profile.get("row_count", 0)
        ccnt = profile.get("column_count", 0)
        qscore = profile.get("quality_score")
        return (
            f"Dataset '{tname}' contains {rcnt:,} rows across {ccnt} columns (quality score {qscore}/100).",
            [],
        )

    if anomalies and not rows:
        lines = []
        for item in anomalies[:5]:
            rec = item.get("record_id") or f"row {item.get('row_index')}"
            obs = item.get("observed_value")
            method = item.get("method")
            col = item.get("column_name")
            lines.append(f"- **{rec}** (`{col}` = {obs} via {method}): {item.get('explanation')}")
        ans = f"Detected {len(anomalies)} verified statistical anomaly finding(s):\n" + "\n".join(lines)
        return ans, [
            f"{item.get('record_id') or item.get('row_index')}: "
            f"{item.get('column_name')}={item.get('observed_value')}"
            for item in anomalies[:3]
        ]

    if not rows:
        prefix = (
            f"{resolution.definition_disclosure} " if resolution and resolution.definition_disclosure else ""
        )
        return (
            f"{prefix}The executed analytical query returned 0 matching records for this request.",
            ["Zero matching rows were returned by the executed DuckDB query."],
        )

    def _row_summary(row: dict[str, Any]) -> str:
        parts = [f"{c}: {_format_cell_value(c, row.get(c))}" for c in (columns or list(row.keys()))[:5]]
        return ", ".join(parts)

    disclosure = (
        f"{resolution.definition_disclosure} " if resolution and resolution.definition_disclosure else ""
    )
    scope_prefix = (
        f"Within the truncated {len(rows)}-row result set (not guaranteed to reflect full-dataset extrema), "
        if truncated
        else ""
    )
    summary = compute_verified_table_summary(rows, columns=columns)
    primary_col = _select_primary_measure(summary, resolution)

    if summary.temporal_col and primary_col and primary_col in summary.extrema and len(rows) >= 2:
        ex = summary.extrema[primary_col]
        tcol = summary.temporal_col
        max_labels = ", ".join(str(rows[i].get(tcol)) for i in sorted(ex.max_indices))
        min_labels = ", ".join(str(rows[i].get(tcol)) for i in sorted(ex.min_indices))
        max_str = _format_cell_value(primary_col, ex.max_val)
        min_str = _format_cell_value(primary_col, ex.min_val)

        insights: list[str] = [
            f"Peak observed `{primary_col}`: {max_str} in {max_labels}.",
            f"Lowest observed `{primary_col}`: {min_str} in {min_labels}.",
        ]
        if ex.first_idx is not None and ex.last_idx is not None and ex.overall_delta is not None:
            f_lbl = str(rows[ex.first_idx].get(tcol))
            l_lbl = str(rows[ex.last_idx].get(tcol))
            f_str = _format_cell_value(primary_col, ex.values_by_row[ex.first_idx])
            l_str = _format_cell_value(primary_col, ex.values_by_row[ex.last_idx])
            chg_str = _format_signed_delta(primary_col, ex.overall_delta)
            pct_note = f" ({ex.overall_pct:+.1f}%)" if ex.overall_pct is not None else ""
            insights.append(
                f"Span from {f_lbl} ({f_str}) to {l_lbl} ({l_str}): overall change {chg_str}{pct_note}."
            )
        if ex.largest_increase is not None:
            inc = ex.largest_increase
            pct_txt = f" ({inc.pct:+.1f}%)" if inc.pct is not None else ""
            insights.append(
                f"Largest observed increase: {inc.prev_label} to {inc.curr_label} "
                f"({_format_signed_delta(primary_col, inc.delta)}{pct_txt})."
            )
        if ex.largest_decrease is not None:
            dec = ex.largest_decrease
            pct_txt = f" ({dec.pct:+.1f}%)" if dec.pct is not None else ""
            insights.append(
                f"Largest observed decline: {dec.prev_label} to {dec.curr_label} "
                f"({_format_signed_delta(primary_col, dec.delta)}{pct_txt})."
            )
        if summary.missing_month_gaps > 0:
            insights.append(
                f"Note: {summary.missing_month_gaps} intermediate calendar month(s) "
                "are absent from this series."
            )

        answer = (
            f"{disclosure}{scope_prefix}Across {len(rows)} chronological period(s) in `{tcol}`, "
            f"observed `{primary_col}` peaked in {max_labels} ({max_str}) and reached its lowest point "
            f"in {min_labels} ({min_str})."
        )
        return answer, insights[:5]

    top_str = _row_summary(rows[0])
    insights = [_row_summary(r) for r in rows[:5]]
    answer = (
        f"{disclosure}{scope_prefix}Verified analytical query returned {len(rows)} row(s). "
        f"Top returned record: {top_str}."
    )
    return answer, insights


def serialize_computed_summary(
    rows: list[dict[str, Any]],
    *,
    columns: list[str] | None = None,
    truncated: bool = False,
) -> dict[str, Any] | None:
    """Return compact deterministic extrema & chronological stats for Stage 9 prompt grounding."""
    if not rows:
        return None
    summary = compute_verified_table_summary(rows, columns=columns)
    if not summary.extrema:
        return None
    measures_payload: dict[str, Any] = {}
    for col, ex in summary.extrema.items():
        entry: dict[str, Any] = {
            "max_value": ex.max_val,
            "max_rows": [_row_period_label(rows[i], summary.temporal_col) for i in sorted(ex.max_indices)][
                :5
            ],
            "min_value": ex.min_val,
            "min_rows": [_row_period_label(rows[i], summary.temporal_col) for i in sorted(ex.min_indices)][
                :5
            ],
        }
        if summary.temporal_col and ex.first_idx is not None and ex.last_idx is not None:
            entry["first_period"] = _row_period_label(rows[ex.first_idx], summary.temporal_col)
            entry["first_value"] = ex.values_by_row[ex.first_idx]
            entry["last_period"] = _row_period_label(rows[ex.last_idx], summary.temporal_col)
            entry["last_value"] = ex.values_by_row[ex.last_idx]
            if ex.overall_delta is not None:
                entry["overall_change"] = round(ex.overall_delta, 4)
            if ex.overall_pct is not None:
                entry["overall_pct"] = round(ex.overall_pct, 2)
            if ex.largest_increase is not None:
                entry["largest_increase"] = {
                    "from": ex.largest_increase.prev_label,
                    "to": ex.largest_increase.curr_label,
                    "delta": round(ex.largest_increase.delta, 4),
                }
            if ex.largest_decrease is not None:
                entry["largest_decrease"] = {
                    "from": ex.largest_decrease.prev_label,
                    "to": ex.largest_decrease.curr_label,
                    "delta": round(ex.largest_decrease.delta, 4),
                }
        measures_payload[col] = entry
    return {
        "row_count": len(rows),
        "truncated": truncated,
        "temporal_column": summary.temporal_col,
        "missing_month_gaps": summary.missing_month_gaps,
        "measures": measures_payload,
    }
