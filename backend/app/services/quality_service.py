"""Session-wide data quality aggregation and cross-dataset referential integrity checks."""

from __future__ import annotations

from app.repositories.dataset_repo import DatasetRepository
from app.repositories.relationship_repo import RelationshipRepository
from app.schemas.dataset import DataQualityFinding, SessionQualitySummaryResponse
from app.services.csv_ingestion import CsvIngestionService


class QualityService:
    """Computes aggregated session quality summaries and cross-dataset referential diagnostics."""

    def __init__(
        self,
        *,
        dataset_repo: DatasetRepository,
        relationship_repo: RelationshipRepository,
        ingestion_service: CsvIngestionService,
    ) -> None:
        self._dataset_repo = dataset_repo
        self._rel_repo = relationship_repo
        self._ingestion = ingestion_service

    def summarize_session(self, session_id: str) -> SessionQualitySummaryResponse:
        records = self._dataset_repo.list_by_session(session_id)
        if not records:
            return SessionQualitySummaryResponse(
                session_id=session_id,
                dataset_count=0,
                total_rows=0,
                mean_quality_score=None,
                total_findings=0,
                severity_counts={"critical": 0, "warning": 0, "info": 0},
                scoring_formula=(
                    "100 - min(35, missing_cell_pct*0.7) - min(20, duplicate_row_pct*0.5) "
                    "- min(15, empty_cols*5) - min(15, mixed_cols*5) - min(15, date_format_issues*3)"
                ),
            )

        reports = [self._dataset_repo.parse_quality_report(r) for r in records]
        severity_counts = {"critical": 0, "warning": 0, "info": 0}
        for rep in reports:
            for f in rep.findings:
                severity_counts[f.severity] = severity_counts.get(f.severity, 0) + 1

        cross_findings: list[DataQualityFinding] = []
        rels = self._rel_repo.list_by_session(session_id)
        frames = {r.id: self._ingestion.load_typed_dataframe(r) for r in records}
        by_id = {r.id: r for r in records}

        for rel in rels:
            ldf = frames.get(rel.left_dataset_id)
            rdf = frames.get(rel.right_dataset_id)
            lrec = by_id.get(rel.left_dataset_id)
            rrec = by_id.get(rel.right_dataset_id)
            if ldf is None or rdf is None or lrec is None or rrec is None:
                continue
            if rel.left_column not in ldf.columns or rel.right_column not in rdf.columns:
                continue

            l_vals = set(ldf[rel.left_column].dropna().astype(str).tolist())
            r_vals = set(rdf[rel.right_column].dropna().astype(str).tolist())
            unmatched_left = len(l_vals - r_vals)
            unmatched_right = len(r_vals - l_vals)

            if unmatched_left > 0:
                pct = round((unmatched_left / max(len(l_vals), 1)) * 100.0, 2)
                cross_findings.append(
                    DataQualityFinding(
                        check_id="DQ_REFERENTIAL_INTEGRITY",
                        severity="warning" if rel.confirmed else "info",
                        dataset_id=lrec.id,
                        table_name=lrec.table_name,
                        column_name=rel.left_column,
                        affected_rows=unmatched_left,
                        affected_pct=pct,
                        explanation=(
                            f"{unmatched_left} distinct key(s) in {rel.left_table}.{rel.left_column} have "
                            f"no matching record in {rel.right_table}.{rel.right_column}."
                        ),
                        remediation=(
                            "Use LEFT JOIN to inspect unmatched rows or reconcile lookup table coverage."
                        ),
                    )
                )

            if rel.cardinality == "many_to_many":
                cross_findings.append(
                    DataQualityFinding(
                        check_id="DQ_RELATIONSHIP_RISK",
                        severity="warning" if not rel.confirmed else "info",
                        dataset_id=lrec.id,
                        table_name=f"{rel.left_table} <-> {rel.right_table}",
                        column_name=f"{rel.left_column} = {rel.right_column}",
                        affected_rows=min(lrec.row_count, rrec.row_count),
                        affected_pct=round(rel.match_ratio * 100.0, 2),
                        explanation=(
                            f"Relationship {rel.left_table}.{rel.left_column} = "
                            f"{rel.right_table}.{rel.right_column} is classified as many_to_many "
                            f"(match overlap {rel.match_ratio * 100:.1f}%, "
                            f"unmatched right={unmatched_right}); joining directly can multiply rows."
                        ),
                        remediation=(
                            "Pre-aggregate at join-key granularity or inspect preview before joining."
                        ),
                    )
                )

        for cf in cross_findings:
            severity_counts[cf.severity] = severity_counts.get(cf.severity, 0) + 1

        total_rows = sum(r.row_count for r in records)
        mean_score = round(sum(r.quality_score for r in records) / len(records), 2)
        formula = reports[0].breakdown.formula

        return SessionQualitySummaryResponse(
            session_id=session_id,
            dataset_count=len(records),
            total_rows=total_rows,
            mean_quality_score=mean_score,
            total_findings=sum(len(rep.findings) for rep in reports) + len(cross_findings),
            severity_counts=severity_counts,
            scoring_formula=formula,
            datasets=reports,
            cross_dataset_findings=cross_findings,
        )
