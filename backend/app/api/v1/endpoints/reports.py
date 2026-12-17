"""Session-scoped analytical report compilation, preview, confined download, and deletion endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response, status
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from app.api.deps import get_report_repo, get_report_service, verify_session_access
from app.repositories.report_repo import ReportRepository
from app.repositories.session_repo import SessionRecord
from app.schemas.report import ReportArtifactSummary, ReportGenerateRequest, ReportListResponse
from app.services.report_service import ReportService

router = APIRouter(prefix="/sessions/{session_id}/reports", tags=["reports"])

_MEDIA_TYPES = {
    "pdf": "application/pdf",
    "csv": "text/csv; charset=utf-8",
    "markdown": "text/markdown; charset=utf-8",
    "html": "text/html; charset=utf-8",
}


@router.post(
    "",
    response_model=ReportArtifactSummary,
    status_code=status.HTTP_201_CREATED,
    summary="Compile a deterministic report artifact (PDF, CSV, Markdown, or HTML)",
)
async def create_report(
    payload: ReportGenerateRequest,
    session: SessionRecord = Depends(verify_session_access),
    service: ReportService = Depends(get_report_service),
) -> ReportArtifactSummary:
    return await run_in_threadpool(service.generate, session.id, payload)


@router.get(
    "",
    response_model=ReportListResponse,
    summary="List active generated report artifacts in the session",
)
def list_reports(
    session: SessionRecord = Depends(verify_session_access),
    repo: ReportRepository = Depends(get_report_repo),
) -> ReportListResponse:
    items = [repo.to_summary(rec) for rec in repo.list_by_session(session.id)]
    return ReportListResponse(reports=items)


@router.get(
    "/{report_id}",
    response_model=ReportArtifactSummary,
    summary="Retrieve report metadata and deterministic preview sections",
)
def get_report(
    report_id: str,
    session: SessionRecord = Depends(verify_session_access),
    service: ReportService = Depends(get_report_service),
) -> ReportArtifactSummary:
    return service.get_summary(session.id, report_id)


@router.get(
    "/{report_id}/download",
    summary="Download confined report artifact securely",
)
def download_report(
    report_id: str,
    session: SessionRecord = Depends(verify_session_access),
    service: ReportService = Depends(get_report_service),
) -> FileResponse:
    confined_path, summary = service.get_download_info(session.id, report_id)
    return FileResponse(
        path=confined_path,
        media_type=_MEDIA_TYPES[summary.format],
        filename=summary.safe_filename,
        headers={
            "Content-Disposition": f'attachment; filename="{summary.safe_filename}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.delete(
    "/{report_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a generated report artifact from session metadata and storage",
)
def delete_report(
    report_id: str,
    session: SessionRecord = Depends(verify_session_access),
    service: ReportService = Depends(get_report_service),
) -> Response:
    service.delete_report(session.id, report_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
