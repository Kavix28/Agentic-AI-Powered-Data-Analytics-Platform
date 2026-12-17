"""Unit tests for generalized MetricResolver and strict numerical grounding checks."""

from __future__ import annotations

from app.schemas.dataset import ColumnSchema, DatasetSummary
from app.schemas.relationship import RelationshipSchema
from app.services.grounding import (
    build_deterministic_fallback_narrative,
    verify_narrative_grounding,
)
from app.services.metric_resolver import MetricResolver, validate_sql_metric_alignment


def _make_dataset(
    dataset_id: str,
    table_name: str,
    cols: list[tuple[str, str, str]],
) -> DatasetSummary:
    return DatasetSummary(
        dataset_id=dataset_id,
        session_id="sess_test1234567890",
        original_filename=f"{table_name}.csv",
        table_name=table_name,
        file_size_bytes=512,
        sha256="abc123",
        row_count=20,
        column_count=len(cols),
        missing_value_count=0,
        duplicate_row_count=0,
        quality_score=100.0,
        processing_status="ready",
        created_at="2026-01-01T00:00:00Z",
        columns=[
            ColumnSchema(
                column_id=f"col_{dataset_id}_{idx}",
                ordinal_position=idx,
                column_name=name,
                original_name=name,
                logical_type=ltype,  # type: ignore[arg-type]
                physical_type="DOUBLE" if ltype == "float" else "VARCHAR",
                nullable=False,
                missing_count=0,
                missing_pct=0.0,
                unique_count=10,
                classification=cls,  # type: ignore[arg-type]
            )
            for idx, (name, ltype, cls) in enumerate(cols)
        ],
        preview_rows=[],
        suggested_questions=[],
    )


def test_metric_resolver_generalizes_to_unrelated_schemas_and_renamed_columns() -> None:
    resolver = MetricResolver()

    # 1. Completely renamed e-commerce schema: inventory_orders + catalog_items with net_income
    inv = _make_dataset(
        "ds_inv",
        "inventory_orders",
        [
            ("order_code", "string", "identifier"),
            ("item_sku", "string", "identifier"),
            ("turnover", "float", "numeric"),
            ("net_income", "float", "numeric"),
            ("order_dt", "date", "temporal"),
        ],
    )
    items = _make_dataset(
        "ds_cat",
        "catalog_items",
        [
            ("item_sku", "string", "identifier"),
            ("item_title", "string", "categorical"),
        ],
    )
    rels = [
        RelationshipSchema(
            relationship_id="rel_1",
            session_id="sess_test1234567890",
            left_dataset_id="ds_inv",
            left_table="inventory_orders",
            left_column="item_sku",
            right_dataset_id="ds_cat",
            right_table="catalog_items",
            right_column="item_sku",
            cardinality="many_to_one",
            confidence_score=0.95,
            match_ratio=1.0,
            confirmed=True,
            created_at="2026-01-01T00:00:00Z",
        )
    ]

    res = resolver.resolve(
        question="Which items are underperforming?",
        datasets=[inv, items],
        relationships=rels,
    )
    assert res.concept == "underperformance"
    assert res.requires_profit_alignment is True
    assert "net_income" in res.required_sql_columns
    assert "net_income" in res.definition_disclosure

    # 2. Derivable profit (billing - expenses) when explicit profit column does not exist
    services = _make_dataset(
        "ds_srv",
        "cloud_services",
        [
            ("service_id", "string", "identifier"),
            ("service_name", "string", "categorical"),
            ("billing", "float", "numeric"),
            ("expenses", "float", "numeric"),
        ],
    )
    res_derived = resolver.resolve(
        question="Which offerings are loss-making or underperforming?",
        datasets=[services],
        relationships=[],
    )
    assert res_derived.derived_profit == ("billing", "expenses")
    assert set(res_derived.required_sql_columns) == {"billing", "expenses"}

    # 3. Explicit metric override: user requests revenue underperformance instead of profit
    res_rev = resolver.resolve(
        question="Which items are underperforming based on lowest revenue?",
        datasets=[inv, items],
        relationships=rels,
    )
    assert res_rev.explicit_user_metric is True
    assert res_rev.required_sql_columns == ["turnover"]

    # 4. Ambiguous schema lacking business metrics triggers clarification instead of guessing
    raw = _make_dataset(
        "ds_raw",
        "sensor_readings",
        [
            ("sensor_id", "string", "identifier"),
            ("weight_kg", "float", "numeric"),
        ],
    )
    res_clarify = resolver.resolve(
        question="Which sensors are underperforming?",
        datasets=[raw],
        relationships=[],
    )
    assert res_clarify.needs_clarification is True
    assert res_clarify.clarification_question is not None


def test_sql_metric_alignment_rejects_revenue_substitution_for_underperformance() -> None:
    resolver = MetricResolver()
    inv = _make_dataset(
        "ds_inv",
        "inventory_orders",
        [
            ("item_sku", "string", "identifier"),
            ("turnover", "float", "numeric"),
            ("net_income", "float", "numeric"),
        ],
    )
    res = resolver.resolve(
        question="Which items are underperforming?",
        datasets=[inv],
        relationships=[],
    )

    bad_sql = (
        "SELECT item_sku, SUM(turnover) AS total_rev FROM inventory_orders "
        "GROUP BY item_sku ORDER BY total_rev DESC LIMIT 10"
    )
    err = validate_sql_metric_alignment(bad_sql, res)
    assert err is not None
    assert "net_income" in err

    good_sql = (
        "SELECT item_sku, SUM(net_income) AS total_net_income FROM inventory_orders "
        "GROUP BY item_sku HAVING ROUND(SUM(net_income), 2) < 0 ORDER BY total_net_income ASC"
    )
    assert validate_sql_metric_alignment(good_sql, res) is None


def test_grounding_catches_invented_wrong_entity_ranking_pct_empty_scale_and_negative() -> None:
    rows = [
        {"region": "West", "total_revenue": 12000.0},
        {"region": "East", "total_revenue": 8500.0},
    ]
    payload = {"rows": rows}

    # 1. Valid grounded answer + derived percentage (12000 / 20500 = 58.5%) passes cleanly
    ok = verify_narrative_grounding(
        texts=["West led with $12,000.00 (58.5% of total), followed by East at $8,500.00."],
        verified_payload=payload,
    )
    assert ok.passed is True
    assert ok.should_replace_narrative is False

    # 2. Invented number
    inv = verify_narrative_grounding(
        texts=["West led with $99,999.00 in total revenue."],
        verified_payload=payload,
    )
    assert "INVENTED_NUMBER" in inv.violation_codes
    assert inv.should_replace_narrative is True

    # 3. Wrong entity-value assignment
    wrong_ent = verify_narrative_grounding(
        texts=["East generated $12,000.00 in revenue."],
        verified_payload=payload,
    )
    assert "ENTITY_VALUE_MISMATCH" in wrong_ent.violation_codes
    assert wrong_ent.should_replace_narrative is True

    # 4. Incorrect ranking claim
    bad_rank = verify_narrative_grounding(
        texts=["East generated the highest revenue at $8,500.00."],
        verified_payload=payload,
    )
    assert "INCORRECT_RANKING" in bad_rank.violation_codes
    assert bad_rank.should_replace_narrative is True

    # 5. Unsupported percentage
    bad_pct = verify_narrative_grounding(
        texts=["West accounted for 73.2% of regional revenue."],
        verified_payload=payload,
    )
    assert "UNSUPPORTED_PERCENTAGE" in bad_pct.violation_codes
    assert bad_pct.should_replace_narrative is True

    # 6. Empty results falsely reported as populated
    empty_bad = verify_narrative_grounding(
        texts=["The top region generated $5,000.00 in sales."],
        verified_payload={"rows": []},
    )
    assert "EMPTY_RESULT_MISMATCH" in empty_bad.violation_codes
    assert empty_bad.should_replace_narrative is True

    # 7. Truncated completeness exaggeration
    trunc_bad = verify_narrative_grounding(
        texts=["Showing all records across the entire dataset with $12,000.00 for West."],
        verified_payload=payload,
        truncated=True,
    )
    assert "TRUNCATION_MISREPRESENTATION" in trunc_bad.violation_codes

    # 8. Unit / scale (~1000x) mismatch
    scale_bad = verify_narrative_grounding(
        texts=["West revenue was $12.00."],
        verified_payload=payload,
    )
    assert "UNIT_OR_SCALE_MISMATCH" in scale_bad.violation_codes

    # 9. Negative value sign dropped (2719 reported positively without loss/negative cue)
    neg_payload = {"rows": [{"product_id": "P007", "total_profit": -2719.0}]}
    sign_bad = verify_narrative_grounding(
        texts=["P007 earned $2,719.00."],
        verified_payload=neg_payload,
    )
    assert "NEGATIVE_VALUE_SIGN_MISMATCH" in sign_bad.violation_codes

    # 10. Deterministic fallback currency & sign formatting
    ans, insights = build_deterministic_fallback_narrative(
        question="Which products are underperforming?",
        columns=["product_id", "total_profit"],
        rows=[{"product_id": "P007", "total_profit": -2719.0}],
        anomalies=[],
    )
    assert "-$2,719.00" in ans
    assert "-$2,719.00" in insights[0]


def test_comparative_grounding_catches_temporal_aliases_and_unsorted_rows() -> None:
    # Unrelated non-retail monthly dataset in reverse/unsorted chronological order
    unsorted_clinic_rows = [
        {"billing_month": "2025-04", "net_billings": 28400.0, "visit_count": 410},
        {"billing_month": "2025-01", "net_billings": 15200.0, "visit_count": 210},
        {"billing_month": "2025-03", "net_billings": 64900.5, "visit_count": 780},
        {"billing_month": "2025-02", "net_billings": 9150.25, "visit_count": 140},
    ]
    payload = {"rows": unsorted_clinic_rows}

    # False minimum month using natural English month name ("January 2025") inside a compound sentence
    bad = verify_narrative_grounding(
        texts=[
            "Net billings peaked in March 2025 at $64,900.50, while January 2025 "
            "was the lowest at $15,200.00."
        ],
        verified_payload=payload,
    )
    assert "INCORRECT_RANKING" in bad.violation_codes
    assert bad.should_replace_narrative is True

    # Accurate comparative claims using English month names across unsorted rows must pass
    good = verify_narrative_grounding(
        texts=[
            "Net billings peaked in March 2025 ($64,900.50), hit a trough in February 2025 ($9,150.25), "
            "and saw the largest increase in March 2025 (+$55,750.25)."
        ],
        verified_payload=payload,
    )
    assert good.passed is True, good.warnings
    assert good.should_replace_narrative is False

    # Deterministic fallback computes exact chronological stats despite unsorted rows
    ans, insights = build_deterministic_fallback_narrative(
        question="Show monthly billing trends",
        columns=["billing_month", "net_billings", "visit_count"],
        rows=unsorted_clinic_rows,
        anomalies=[],
    )
    assert "2025-03" in ans and "2025-02" in ans
    joined = " | ".join(insights)
    assert "Peak observed `net_billings`: 64,900.50 in 2025-03" in joined
    assert "Lowest observed `net_billings`: 9,150.25 in 2025-02" in joined
    assert "2025-01 (15,200.00) to 2025-04 (28,400.00)" in joined
    assert "2025-02 to 2025-03" in joined
    assert "2025-03 to 2025-04" in joined


def test_comparative_grounding_handles_ties_negatives_nulls_multi_measure_gaps_top_n_and_truncation() -> None:
    # 1. Ties & Nulls
    tied_rows = [
        {"plant": "Alpha", "output_mw": 450.0, "outages": 3},
        {"plant": "Beta", "output_mw": 450.0, "outages": 1},
        {"plant": "Gamma", "output_mw": 120.0, "outages": 5},
        {"plant": "Delta", "output_mw": None, "outages": 2},
    ]
    tie_ok = verify_narrative_grounding(
        texts=["Beta delivered the highest output_mw at 450.00 and lowest outages (1)."],
        verified_payload={"rows": tied_rows},
    )
    assert tie_ok.passed is True, tie_ok.warnings

    null_bad = verify_narrative_grounding(
        texts=["Delta recorded the lowest output_mw."],
        verified_payload={"rows": tied_rows},
    )
    assert "INCORRECT_RANKING" in null_bad.violation_codes

    # Wrong measure claim vs valid second-highest
    wrong_measure = verify_narrative_grounding(
        texts=["Gamma achieved the highest output_mw at 120.00."],
        verified_payload={"rows": tied_rows},
    )
    assert "INCORRECT_RANKING" in wrong_measure.violation_codes

    # Pairwise comparison & Top 2 validation
    pair_bad = verify_narrative_grounding(
        texts=["Gamma outperformed Alpha in output_mw."],
        verified_payload={"rows": tied_rows},
    )
    assert "INCORRECT_RANKING" in pair_bad.violation_codes

    top2_bad = verify_narrative_grounding(
        texts=["Top 2 plants by output_mw include Gamma."],
        verified_payload={"rows": tied_rows},
    )
    assert "INCORRECT_RANKING" in top2_bad.violation_codes

    # 2. Negative extrema & largest loss
    neg_rows = [
        {"route_code": "R1", "operating_margin": -840.0},
        {"route_code": "R2", "operating_margin": -115.0},
        {"route_code": "R3", "operating_margin": 420.0},
    ]
    neg_ok = verify_narrative_grounding(
        texts=["R1 suffered the largest loss at -840.00 while R3 had the highest operating_margin (420.00)."],
        verified_payload={"rows": neg_rows},
    )
    assert neg_ok.passed is True, neg_ok.warnings

    neg_bad = verify_narrative_grounding(
        texts=["R2 suffered the largest loss at -115.00."],
        verified_payload={"rows": neg_rows},
    )
    assert "INCORRECT_RANKING" in neg_bad.violation_codes

    # 3. Missing periods notice in deterministic summary
    gap_rows = [
        {"month": "2025-01", "usage_kwh": 1000.0},
        {"month": "2025-04", "usage_kwh": 1400.0},
    ]
    _, gap_insights = build_deterministic_fallback_narrative(
        question="Monthly energy trend",
        columns=["month", "usage_kwh"],
        rows=gap_rows,
        anomalies=[],
    )
    assert any("2 intermediate calendar month(s) are absent" in line for line in gap_insights)

    # 4. Truncated global extrema guard + fallback disclosure
    trunc_extrema = verify_narrative_grounding(
        texts=["Alpha reached the peak output_mw overall at 450.00."],
        verified_payload={"rows": tied_rows[:3]},
        truncated=True,
    )
    assert "TRUNCATED_GLOBAL_EXTREMA" in trunc_extrema.violation_codes
    assert trunc_extrema.should_replace_narrative is True

    trunc_ans, _ = build_deterministic_fallback_narrative(
        question="Highest output",
        columns=["plant", "output_mw"],
        rows=tied_rows[:3],
        anomalies=[],
        truncated=True,
    )
    assert "truncated" in trunc_ans.lower()
