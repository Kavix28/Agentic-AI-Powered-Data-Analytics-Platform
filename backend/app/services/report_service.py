"""Deterministic analytical report compiler and PDF/Markdown/HTML/CSV exporter."""

from __future__ import annotations

import base64
import csv
import html
import io
import logging
import os
import tempfile
import time
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

os.environ.setdefault("MPLCONFIGDIR", str(Path(tempfile.gettempdir()) / "datalens_mpl"))
from matplotlib.backends.backend_agg import FigureCanvasAgg  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Image as RLImage
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.core.config import Settings
from app.core.exceptions import AppError
from app.core.ids import generate_id, utc_after_hours_iso, utc_now_iso
from app.repositories.conversation_repo import ConversationRepository
from app.repositories.dashboard_repo import DashboardRepository
from app.repositories.dataset_repo import DatasetRepository
from app.repositories.report_repo import ReportRecord, ReportRepository
from app.schemas.anomaly import AnomalyDetectRequest
from app.schemas.chart import PlotlyChartSpec
from app.schemas.report import (
    ReportArtifactSummary,
    ReportGenerateRequest,
    ReportPreviewPayload,
    ReportSectionKey,
)
from app.services.anomaly_detector import AnomalyDetector
from app.services.file_store import FileStore

logger = logging.getLogger(__name__)
_FORMULA_PREFIX_RE = ("=", "+", "-", "@", "\t", "\r")
_FORMAT_EXT = {"pdf": "pdf", "csv": "csv", "markdown": "md", "html": "html"}


def sanitize_csv_cell(value: Any) -> str:
    """Escape spreadsheet formula-injection prefixes on strings while preserving numbers."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    text = str(value)
    if text and text[0] in _FORMULA_PREFIX_RE:
        text = "'" + text
    return text


def _render_chart_png(spec: PlotlyChartSpec) -> bytes | None:
    """Render supported PlotlyChartSpec safely into headless PNG bytes via Matplotlib."""
    if not spec.data:
        return None
    trace = spec.data[0]
    fig = Figure(figsize=(6.4, 3.2), dpi=130)
    FigureCanvasAgg(fig)
    ax = fig.add_subplot(111)
    ctype = spec.chart_type

    try:
        if ctype == "bar":
            x_vals = [str(v)[:20] for v in (trace.get("x") or [])]
            y_vals = [float(v) for v in (trace.get("y") or [])]
            if not x_vals or len(x_vals) != len(y_vals):
                return None
            ax.bar(x_vals, y_vals, color="#14B8A6")
            if len(x_vals) > 5:
                ax.tick_params(axis="x", labelrotation=28, labelsize=8)
        elif ctype == "line":
            x_vals = [str(v)[:16] for v in (trace.get("x") or [])]
            y_vals = [float(v) for v in (trace.get("y") or [])]
            if not x_vals or len(x_vals) != len(y_vals):
                return None
            ax.plot(x_vals, y_vals, marker="o", color="#14B8A6", linewidth=2)
            if len(x_vals) > 5:
                ax.tick_params(axis="x", labelrotation=28, labelsize=8)
        elif ctype == "pie":
            labels = [str(v)[:18] for v in (trace.get("labels") or [])]
            vals = [float(v) for v in (trace.get("values") or [])]
            if not vals or sum(vals) <= 0:
                return None
            ax.pie(vals, labels=labels, autopct="%1.1f%%", textprops={"fontsize": 8})
        elif ctype == "scatter":
            xs = [float(v) for v in (trace.get("x") or [])]
            ys = [float(v) for v in (trace.get("y") or [])]
            if not xs or len(xs) != len(ys):
                return None
            ax.scatter(xs, ys, color="#6366F1", alpha=0.8)
        elif ctype == "histogram":
            xs = [float(v) for v in (trace.get("x") or [])]
            if not xs:
                return None
            ax.hist(xs, bins=min(20, max(5, len(xs) // 8)), color="#14B8A6", edgecolor="#0F172A")
        elif ctype == "box":
            ys = [float(v) for v in (trace.get("y") or trace.get("x") or [])]
            if not ys:
                return None
            ax.boxplot(ys, orientation="horizontal")
        else:
            return None

        ax.set_title(spec.title[:70], fontsize=10, fontweight="bold", color="#0F172A")
        ax.grid(True, linestyle="--", alpha=0.3)
        fig.tight_layout()
        buf = io.BytesIO()
        fig.savefig(buf, format="png")
        return buf.getvalue()
    except Exception:
        return None


class ReportService:
    """Session-scoped deterministic report builder with bounded PDF/MD/HTML/CSV exports."""

    def __init__(
        self,
        *,
        dataset_repo: DatasetRepository,
        conv_repo: ConversationRepository,
        dashboard_repo: DashboardRepository,
        report_repo: ReportRepository,
        anomaly_detector: AnomalyDetector,
        file_store: FileStore,
        settings: Settings,
    ) -> None:
        self._dataset_repo = dataset_repo
        self._conv_repo = conv_repo
        self._dashboard_repo = dashboard_repo
        self._report_repo = report_repo
        self._anomaly = anomaly_detector
        self._file_store = file_store
        self._settings = settings

    def generate(self, session_id: str, req: ReportGenerateRequest) -> ReportArtifactSummary:
        started = time.perf_counter()
        report_id = generate_id("rep", 12)
        created_at = utc_now_iso()
        expires_at = utc_after_hours_iso(self._settings.session_ttl_hours)

        session_datasets = self._dataset_repo.list_by_session(session_id)
        ds_by_id = {d.id: d for d in session_datasets}

        target_datasets = []
        if req.dataset_ids:
            for did in req.dataset_ids:
                if did not in ds_by_id:
                    raise AppError(
                        status_code=404,
                        code="DATASET_NOT_FOUND",
                        message=f"Dataset '{did}' was not found in this session.",
                    )
                target_datasets.append(ds_by_id[did])
        else:
            target_datasets = session_datasets

        analyses = []
        for aid in req.analysis_ids:
            run = self._conv_repo.get_analysis_run(session_id, aid)
            if run is None or run.response is None:
                raise AppError(
                    status_code=404,
                    code="ANALYSIS_NOT_FOUND",
                    message=f"Analysis '{aid}' was not found in this session.",
                )
            analyses.append(run.response)

        dashboard = None
        if req.dashboard_id:
            dashboard = self._dashboard_repo.get(session_id, req.dashboard_id)
            if dashboard is None:
                raise AppError(
                    status_code=404,
                    code="DASHBOARD_NOT_FOUND",
                    message=f"Dashboard '{req.dashboard_id}' was not found in this session.",
                )

        if not target_datasets and not analyses and dashboard is None:
            raise AppError(
                status_code=400,
                code="EMPTY_REPORT_SCOPE",
                message=(
                    "Select at least one dataset, completed analysis, or generated dashboard "
                    "before exporting."
                ),
            )

        selected_sections: set[ReportSectionKey] = set(req.sections)
        dataset_overviews: list[dict[str, Any]] = []
        quality_findings: list[dict[str, Any]] = []
        for rec in target_datasets:
            dataset_overviews.append(
                {
                    "table_name": rec.table_name,
                    "filename": rec.original_filename,
                    "rows": rec.row_count,
                    "columns": rec.column_count,
                    "quality_score": rec.quality_score,
                    "missing_cells": rec.missing_value_count,
                    "duplicate_rows": rec.duplicate_row_count,
                }
            )
            if req.include_quality and "quality" in selected_sections:
                qr = self._dataset_repo.parse_quality_report(rec)
                for f in qr.findings[:20]:
                    quality_findings.append(
                        {
                            "dataset": rec.table_name,
                            "severity": f.severity,
                            "check_id": f.check_id,
                            "column": f.column_name or "dataset-level",
                            "affected_rows": f.affected_rows,
                            "explanation": f.explanation,
                        }
                    )

        kpis: list[dict[str, Any]] = []
        charts: list[PlotlyChartSpec] = []
        insights: list[str] = []
        tables: list[dict[str, Any]] = []
        anomalies: list[dict[str, Any]] = []
        methodology: list[str] = []
        validated_sql: list[str] = []
        assumptions: list[str] = []
        limitations: list[str] = []

        if dashboard is not None:
            insights.extend(dashboard.insights)
            limitations.extend(dashboard.warnings)
            for w in dashboard.widgets:
                if w.widget_type == "kpi" and "kpis" in selected_sections:
                    kpis.append(
                        {
                            "title": w.title,
                            "value": w.formatted_value or str(w.value),
                            "metric": w.metric_definition,
                        }
                    )
                if w.chart is not None and "charts" in selected_sections:
                    charts.append(w.chart)
                if w.validated_sql and "sql" in selected_sections and w.validated_sql not in validated_sql:
                    validated_sql.append(w.validated_sql)
                if "methodology" in selected_sections and w.methodology not in methodology:
                    methodology.append(f"{w.title}: {w.methodology}")

        max_rows_cap = self._settings.max_report_rows
        total_rows_written = 0

        for run in analyses:
            if "insights" in selected_sections:
                for ins in run.insights:
                    if ins not in insights:
                        insights.append(ins)
            if "charts" in selected_sections:
                charts.extend(run.charts)
            if "tables" in selected_sections and run.table_columns and run.table_rows:
                remaining = max(0, max_rows_cap - total_rows_written)
                if remaining > 0:
                    slice_rows = run.table_rows[:remaining]
                    total_rows_written += len(slice_rows)
                    tables.append(
                        {
                            "title": f"Analysis Result ({run.intent})",
                            "columns": run.table_columns,
                            "rows": slice_rows,
                        }
                    )
            if "anomalies" in selected_sections and run.anomalies:
                for a in run.anomalies[:50]:
                    anomalies.append(a.model_dump())
            if "sql" in selected_sections and run.sql and run.sql not in validated_sql:
                validated_sql.append(run.sql)
            if "methodology" in selected_sections and run.evidence.methodology:
                methodology.append(run.evidence.methodology)
            if "assumptions_limitations" in selected_sections:
                assumptions.extend(run.evidence.assumptions)
                limitations.extend(run.evidence.limitations)

        if req.include_anomalies and "anomalies" in selected_sections and target_datasets:
            anom_res = self._anomaly.detect(
                session_id,
                AnomalyDetectRequest(dataset_id=target_datasets[0].id, method="auto"),
            )
            for item in anom_res.findings[:50]:
                anomalies.append(item.model_dump())
            if "charts" in selected_sections:
                charts.extend(anom_res.charts)

        charts = charts[: self._settings.max_report_charts]
        assumptions = list(dict.fromkeys(assumptions))
        limitations = list(dict.fromkeys(limitations))
        methodology = list(dict.fromkeys(methodology))

        exec_parts = [f"Compiled deterministically on {created_at} across {len(target_datasets)} dataset(s)"]
        if analyses:
            exec_parts.append(f"and {len(analyses)} persisted analysis run(s)")
        if dashboard is not None:
            exec_parts.append(f"plus dashboard '{dashboard.title}'")
        exec_summary = " ".join(exec_parts) + "."
        if analyses and analyses[-1].answer:
            exec_summary = f"{exec_summary}\n\n{analyses[-1].answer}"

        preview = ReportPreviewPayload(
            executive_summary=exec_summary,
            dataset_overviews=dataset_overviews if "dataset_overview" in selected_sections else [],
            kpis=kpis if "kpis" in selected_sections else [],
            insights=insights if "insights" in selected_sections else [],
            tables=tables if "tables" in selected_sections else [],
            anomalies=anomalies[:50] if "anomalies" in selected_sections else [],
            quality_findings=quality_findings[:50] if "quality" in selected_sections else [],
            methodology=methodology if "methodology" in selected_sections else [],
            validated_sql=validated_sql if "sql" in selected_sections else [],
            assumptions=assumptions if "assumptions_limitations" in selected_sections else [],
            limitations=limitations if "assumptions_limitations" in selected_sections else [],
        )

        chart_pngs: list[tuple[str, bytes]] = []
        if req.format in ("pdf", "html") and "charts" in selected_sections:
            for c in charts:
                png = _render_chart_png(c)
                if png:
                    chart_pngs.append((c.title, png))

        md_text = self._render_markdown(title=req.title, created_at=created_at, preview=preview)
        target_path = self._file_store.report_file_path(session_id, report_id, _FORMAT_EXT[req.format])

        if req.format == "markdown":
            content_bytes = md_text.encode("utf-8")
        elif req.format == "html":
            content_bytes = self._render_html(
                title=req.title,
                created_at=created_at,
                preview=preview,
                chart_pngs=chart_pngs,
            ).encode("utf-8")
        elif req.format == "csv":
            content_bytes = self._render_csv(preview=preview).encode("utf-8")
        else:
            content_bytes = self._render_pdf(
                title=req.title,
                created_at=created_at,
                preview=preview,
                chart_pngs=chart_pngs,
            )

        if len(content_bytes) > self._settings.max_report_bytes:
            raise AppError(
                status_code=413,
                code="REPORT_TOO_LARGE",
                message=(
                    f"Generated report exceeded maximum size limit ({self._settings.max_report_bytes} bytes)."
                ),
            )

        target_path.write_bytes(content_bytes)
        gen_ms = round((time.perf_counter() - started) * 1000)

        rec = ReportRecord(
            id=report_id,
            session_id=session_id,
            title=req.title,
            format=req.format,
            file_path=str(target_path),
            size_bytes=len(content_bytes),
            row_count=total_rows_written,
            chart_count=len(chart_pngs),
            generation_ms=gen_ms,
            dataset_ids=[r.id for r in target_datasets],
            analysis_ids=req.analysis_ids,
            sections=list(req.sections),
            preview_json=preview.model_dump_json(),
            created_at=created_at,
            expires_at=expires_at,
        )
        self._report_repo.create(rec)
        logger.info(
            "Report artifact generated",
            extra={"report_format": req.format, "report_bytes": len(content_bytes), "duration_ms": gen_ms},
        )
        return self._report_repo.to_summary(rec, include_preview=True, markdown_preview=md_text)

    def get_summary(self, session_id: str, report_id: str) -> ReportArtifactSummary:
        rec = self._report_repo.get(session_id, report_id)
        if rec is None:
            raise AppError(
                status_code=404,
                code="REPORT_NOT_FOUND",
                message=f"Report '{report_id}' was not found in this session.",
            )
        preview = (
            ReportPreviewPayload.model_validate_json(rec.preview_json)
            if rec.preview_json != "{}"
            else ReportPreviewPayload(executive_summary="")
        )
        md_text = self._render_markdown(title=rec.title, created_at=rec.created_at, preview=preview)
        return self._report_repo.to_summary(rec, include_preview=True, markdown_preview=md_text)

    def get_download_info(self, session_id: str, report_id: str) -> tuple[Path, ReportArtifactSummary]:
        rec = self._report_repo.get(session_id, report_id)
        if rec is None:
            raise AppError(
                status_code=404,
                code="REPORT_NOT_FOUND",
                message=f"Report '{report_id}' was not found in this session.",
            )
        confined = self._file_store.report_file_path(session_id, report_id, _FORMAT_EXT[rec.format])
        if not confined.exists() or not confined.is_file():
            raise AppError(
                status_code=404,
                code="REPORT_NOT_FOUND",
                message="Report file artifact is no longer available.",
            )
        return confined, self._report_repo.to_summary(rec)

    def delete_report(self, session_id: str, report_id: str) -> None:
        rec = self._report_repo.delete(session_id, report_id)
        if rec is None:
            raise AppError(
                status_code=404,
                code="REPORT_NOT_FOUND",
                message=f"Report '{report_id}' was not found in this session.",
            )
        self._file_store.delete_file(rec.file_path)

    @staticmethod
    def _render_markdown(*, title: str, created_at: str, preview: ReportPreviewPayload) -> str:
        lines = [
            f"# {title}",
            "",
            "**Brand:** DataLens AI  ",
            f"**Generated (UTC):** {created_at}",
            "",
        ]
        lines.extend(["## Executive Summary", preview.executive_summary, ""])
        if preview.dataset_overviews:
            lines.append("## Dataset Overview")
            lines.append("| Table | Filename | Rows | Columns | Quality Score |")
            lines.append("|---|---|---:|---:|---:|")
            for d in preview.dataset_overviews:
                lines.append(
                    f"| `{d['table_name']}` | {d['filename']} | {d['rows']} | "
                    f"{d['columns']} | {d['quality_score']}/100 |"
                )
            lines.append("")
        if preview.kpis:
            lines.append("## Key Performance Indicators")
            for k in preview.kpis:
                lines.append(f"- **{k['title']}:** {k['value']} (`{k['metric']}`)")
            lines.append("")
        if preview.insights:
            lines.append("## Business Insights")
            for ins in preview.insights:
                lines.append(f"- {ins}")
            lines.append("")
        if preview.tables:
            lines.append("## Result Tables")
            for tbl in preview.tables:
                cols = tbl["columns"]
                lines.append(f"### {tbl['title']}")
                lines.append("| " + " | ".join(str(c) for c in cols) + " |")
                lines.append("| " + " | ".join("---" for _ in cols) + " |")
                for row in tbl["rows"][:100]:
                    lines.append("| " + " | ".join(str(row.get(c, "")) for c in cols) + " |")
                lines.append("")
        if preview.anomalies:
            lines.append("## Anomaly Findings")
            for a in preview.anomalies[:25]:
                rec_lbl = a.get("record_id") or a.get("row_index")
                lines.append(
                    f"- **[{a.get('severity', 'info')}] {rec_lbl}** "
                    f"({a.get('column_name')}={a.get('observed_value')} via {a.get('method')}): "
                    f"{a.get('explanation')}"
                )
            lines.append("")
        if preview.quality_findings:
            lines.append("## Data Quality Findings")
            for qf in preview.quality_findings[:25]:
                lines.append(
                    f"- **[{qf['severity']}] {qf['dataset']}.{qf['column']} "
                    f"({qf['check_id']}):** {qf['explanation']}"
                )
            lines.append("")
        if preview.methodology:
            lines.append("## Analytical Methodology")
            for m in preview.methodology:
                lines.append(f"- {m}")
            lines.append("")
        if preview.validated_sql:
            lines.append("## Validated SQL Queries")
            for sql_txt in preview.validated_sql:
                lines.extend(["```sql", sql_txt, "```", ""])
        if preview.assumptions:
            lines.append("## Assumptions")
            for a in preview.assumptions:
                lines.append(f"- {a}")
            lines.append("")
        if preview.limitations:
            lines.append("## Limitations")
            for lim in preview.limitations:
                lines.append(f"- {lim}")
            lines.append("")
        return "\n".join(lines)

    @staticmethod
    def _render_html(
        *,
        title: str,
        created_at: str,
        preview: ReportPreviewPayload,
        chart_pngs: list[tuple[str, bytes]],
    ) -> str:
        esc = html.escape
        parts = [
            "<!doctype html><html lang='en'><head><meta charset='utf-8'>",
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
            "img-src data:; style-src 'unsafe-inline';\">",
            f"<title>{esc(title)}</title>",
            "<style>body{font-family:Inter,system-ui,sans-serif;max-width:960px;"
            "margin:2rem auto;padding:0 1.25rem;color:#0f172a;line-height:1.55}"
            "h1{color:#0f172a;border-bottom:2px solid #14b8a6;padding-bottom:.4rem}"
            "h2{margin-top:1.75rem;color:#1e293b}"
            "table{width:100%;border-collapse:collapse;margin:.75rem 0;font-size:13px}"
            "th,td{border:1px solid #cbd5e1;padding:6px 8px;text-align:left}th{background:#f1f5f9}"
            "pre{background:#0f172a;color:#f8fafc;padding:12px;border-radius:8px;"
            "overflow-x:auto;font-size:12px}"
            ".kpi-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px}"
            ".kpi{border:1px solid #e2e8f0;border-radius:8px;padding:10px;background:#f8fafc}"
            "img{max-width:100%;border:1px solid #e2e8f0;border-radius:8px;margin:10px 0}"
            "</style></head><body>",
            f"<h1>{esc(title)}</h1>",
            f"<p><strong>Brand:</strong> DataLens AI &bull; "
            f"<strong>Generated (UTC):</strong> {esc(created_at)}</p>",
            f"<h2>Executive Summary</h2><p>{esc(preview.executive_summary)}</p>",
        ]
        if preview.dataset_overviews:
            parts.append(
                "<h2>Dataset Overview</h2><table><thead><tr><th>Table</th><th>Filename</th>"
                "<th>Rows</th><th>Columns</th><th>Quality</th></tr></thead><tbody>"
            )
            for d in preview.dataset_overviews:
                parts.append(
                    f"<tr><td>{esc(str(d['table_name']))}</td><td>{esc(str(d['filename']))}</td>"
                    f"<td>{d['rows']}</td><td>{d['columns']}</td><td>{d['quality_score']}/100</td></tr>"
                )
            parts.append("</tbody></table>")
        if preview.kpis:
            parts.append("<h2>Key Performance Indicators</h2><div class='kpi-grid'>")
            for k in preview.kpis:
                parts.append(
                    f"<div class='kpi'><div><small>{esc(str(k['title']))}</small></div>"
                    f"<strong>{esc(str(k['value']))}</strong><div><small>{esc(str(k['metric']))}</small></div></div>"
                )
            parts.append("</div>")
        if preview.insights:
            parts.append(
                "<h2>Business Insights</h2><ul>"
                + "".join(f"<li>{esc(i)}</li>" for i in preview.insights)
                + "</ul>"
            )
        if chart_pngs:
            parts.append("<h2>Charts</h2>")
            for c_title, png in chart_pngs:
                b64 = base64.b64encode(png).decode("ascii")
                parts.append(
                    f"<div><p><strong>{esc(c_title)}</strong></p>"
                    f"<img alt='{esc(c_title)}' src='data:image/png;base64,{b64}'/></div>"
                )
        if preview.tables:
            parts.append("<h2>Result Tables</h2>")
            for tbl in preview.tables:
                cols = tbl["columns"]
                parts.append(
                    f"<h3>{esc(str(tbl['title']))}</h3><table><thead><tr>"
                    + "".join(f"<th>{esc(str(c))}</th>" for c in cols)
                    + "</tr></thead><tbody>"
                )
                for row in tbl["rows"][:200]:
                    parts.append(
                        "<tr>" + "".join(f"<td>{esc(str(row.get(c, '')))}</td>" for c in cols) + "</tr>"
                    )
                parts.append("</tbody></table>")
        if preview.validated_sql:
            parts.append(
                "<h2>Validated DuckDB SQL</h2>"
                + "".join(f"<pre>{esc(s)}</pre>" for s in preview.validated_sql)
            )
        if preview.methodology:
            parts.append(
                "<h2>Methodology</h2><ul>"
                + "".join(f"<li>{esc(m)}</li>" for m in preview.methodology)
                + "</ul>"
            )
        if preview.assumptions:
            parts.append(
                "<h2>Assumptions</h2><ul>"
                + "".join(f"<li>{esc(a)}</li>" for a in preview.assumptions)
                + "</ul>"
            )
        if preview.limitations:
            parts.append(
                "<h2>Limitations</h2><ul>"
                + "".join(f"<li>{esc(lim)}</li>" for lim in preview.limitations)
                + "</ul>"
            )
        parts.append("</body></html>")
        return "".join(parts)

    @staticmethod
    def _render_csv(*, preview: ReportPreviewPayload) -> str:
        buf = io.StringIO()
        writer = csv.writer(buf, lineterminator="\n")
        if preview.tables:
            for idx, tbl in enumerate(preview.tables):
                if idx > 0:
                    writer.writerow([])
                writer.writerow([sanitize_csv_cell(tbl["title"])])
                cols = tbl["columns"]
                writer.writerow([sanitize_csv_cell(c) for c in cols])
                for row in tbl["rows"]:
                    writer.writerow([sanitize_csv_cell(row.get(c)) for c in cols])
        else:
            writer.writerow(["Section", "Item", "Value"])
            for k in preview.kpis:
                writer.writerow(["KPI", sanitize_csv_cell(k["title"]), sanitize_csv_cell(k["value"])])
            for ins in preview.insights:
                writer.writerow(["Insight", "", sanitize_csv_cell(ins)])
            for d in preview.dataset_overviews:
                writer.writerow(
                    ["Dataset", sanitize_csv_cell(d["table_name"]), f"{d['rows']} rows x {d['columns']} cols"]
                )
        return buf.getvalue()

    @staticmethod
    def _render_pdf(
        *,
        title: str,
        created_at: str,
        preview: ReportPreviewPayload,
        chart_pngs: list[tuple[str, bytes]],
    ) -> bytes:
        buf = io.BytesIO()
        doc = SimpleDocTemplate(
            buf,
            pagesize=letter,
            leftMargin=0.65 * inch,
            rightMargin=0.65 * inch,
            topMargin=0.65 * inch,
            bottomMargin=0.65 * inch,
            title=title,
            author="DataLens AI",
        )
        styles = getSampleStyleSheet()
        h_title = ParagraphStyle(
            "DLTitle",
            parent=styles["Heading1"],
            textColor=colors.HexColor("#0F172A"),
            fontSize=17,
            spaceAfter=6,
        )
        h_sec = ParagraphStyle(
            "DLSection",
            parent=styles["Heading2"],
            textColor=colors.HexColor("#0D9488"),
            fontSize=12,
            spaceBefore=10,
            spaceAfter=4,
        )
        body = ParagraphStyle("DLBody", parent=styles["BodyText"], fontSize=9.5, leading=13)
        code_style = ParagraphStyle(
            "DLCode", parent=styles["Code"], fontSize=8, leading=10.5, backColor=colors.HexColor("#F1F5F9")
        )

        story: list[Any] = [
            Paragraph(xml_escape(title), h_title),
            Paragraph(xml_escape(f"DataLens AI Analytical Report • Generated (UTC): {created_at}"), body),
            Spacer(1, 8),
            Paragraph("Executive Summary", h_sec),
            Paragraph(xml_escape(preview.executive_summary).replace("\n", "<br/>"), body),
        ]

        if preview.dataset_overviews:
            story.append(Paragraph("Dataset Overview", h_sec))
            rows = [["Table", "Filename", "Rows", "Columns", "Quality"]]
            for d in preview.dataset_overviews[:15]:
                rows.append(
                    [
                        str(d["table_name"]),
                        str(d["filename"])[:28],
                        str(d["rows"]),
                        str(d["columns"]),
                        f"{d['quality_score']}/100",
                    ]
                )
            tbl = Table(rows, repeatRows=1)
            tbl.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E2E8F0")),
                        ("FONTSIZE", (0, 0), (-1, -1), 8),
                        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                    ]
                )
            )
            story.extend([tbl, Spacer(1, 6)])

        if preview.kpis:
            story.append(Paragraph("Key Performance Indicators", h_sec))
            k_rows = [["Metric", "Value", "Definition"]]
            for k in preview.kpis[:10]:
                k_rows.append([str(k["title"])[:32], str(k["value"])[:24], str(k["metric"])[:46]])
            ktbl = Table(k_rows, repeatRows=1)
            ktbl.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E2E8F0")),
                        ("FONTSIZE", (0, 0), (-1, -1), 8),
                        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                    ]
                )
            )
            story.extend([ktbl, Spacer(1, 6)])

        if preview.insights:
            story.append(Paragraph("Business Insights", h_sec))
            for ins in preview.insights[:12]:
                story.append(Paragraph(f"• {xml_escape(ins)}", body))

        if chart_pngs:
            story.append(Paragraph("Visualizations", h_sec))
            for _, png in chart_pngs:
                story.append(RLImage(io.BytesIO(png), width=6.2 * inch, height=3.1 * inch))
                story.append(Spacer(1, 6))

        if preview.tables:
            story.append(Paragraph("Result Tables", h_sec))
            for t in preview.tables[:5]:
                cols = t["columns"][:8]
                data_rows = [[str(c)[:18] for c in cols]]
                for r in t["rows"][:40]:
                    data_rows.append([str(r.get(c, ""))[:24] for c in cols])
                rtbl = Table(data_rows, repeatRows=1)
                rtbl.setStyle(
                    TableStyle(
                        [
                            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E2E8F0")),
                            ("FONTSIZE", (0, 0), (-1, -1), 7.5),
                            ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#CBD5E1")),
                        ]
                    )
                )
                story.extend([Paragraph(xml_escape(str(t["title"])), body), rtbl, Spacer(1, 6)])

        if preview.anomalies:
            story.append(Paragraph("Anomaly Findings", h_sec))
            for a in preview.anomalies[:15]:
                rec_lbl = a.get("record_id") or a.get("row_index")
                line = (
                    f"[{a.get('severity', 'info')}] {rec_lbl} "
                    f"({a.get('column_name')}={a.get('observed_value')}): {a.get('explanation')}"
                )
                story.append(Paragraph(f"• {xml_escape(line)}", body))

        if preview.quality_findings:
            story.append(Paragraph("Data Quality Findings", h_sec))
            for qf in preview.quality_findings[:15]:
                line = f"[{qf['severity']}] {qf['dataset']}.{qf['column']}: {qf['explanation']}"
                story.append(Paragraph(f"• {xml_escape(line)}", body))

        if preview.methodology:
            story.append(Paragraph("Analytical Methodology", h_sec))
            for m in preview.methodology[:8]:
                story.append(Paragraph(f"• {xml_escape(m)}", body))

        if preview.validated_sql:
            story.append(Paragraph("Validated SQL Queries", h_sec))
            for s in preview.validated_sql[:5]:
                story.append(Paragraph(xml_escape(s).replace("\n", "<br/>"), code_style))
                story.append(Spacer(1, 4))

        if preview.assumptions:
            story.append(Paragraph("Assumptions", h_sec))
            for a in preview.assumptions[:8]:
                story.append(Paragraph(f"• {xml_escape(a)}", body))

        if preview.limitations:
            story.append(Paragraph("Limitations", h_sec))
            for lim in preview.limitations[:8]:
                story.append(Paragraph(f"• {xml_escape(lim)}", body))

        doc.build(story)
        return buf.getvalue()
