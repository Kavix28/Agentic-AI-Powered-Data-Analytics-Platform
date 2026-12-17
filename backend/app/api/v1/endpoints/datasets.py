"""Session-scoped CSV upload, schema, preview, profile, quality, and deletion endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile, status
from starlette.concurrency import run_in_threadpool

from app.api.deps import (
    get_app_settings,
    get_conversation_repo,
    get_csv_ingestion_service,
    get_dataset_repo,
    get_file_store,
    get_relationship_detector,
    get_relationship_repo,
    verify_session_access,
)
from app.core.config import Settings
from app.core.exceptions import AppError
from app.repositories.conversation_repo import ConversationRepository
from app.repositories.dataset_repo import DatasetRecord, DatasetRepository
from app.repositories.relationship_repo import RelationshipRepository
from app.repositories.session_repo import SessionRecord
from app.schemas.dataset import (
    DataQualityReport,
    DatasetListResponse,
    DatasetPreviewResponse,
    DatasetProfileResponse,
    DatasetSchemaResponse,
    DatasetSummary,
    DatasetUploadResponse,
    UploadFailureItem,
)
from app.services.csv_ingestion import CsvIngestionService
from app.services.file_store import FileStore
from app.services.relationship_detector import RelationshipDetector

router = APIRouter(prefix="/sessions/{session_id}/datasets", tags=["datasets"])


def _get_session_dataset_or_404(
    repo: DatasetRepository,
    session_id: str,
    dataset_id: str,
) -> DatasetRecord:
    record = repo.get(session_id, dataset_id)
    if record is None:
        raise AppError(
            status_code=404,
            code="DATASET_NOT_FOUND",
            message=f"Dataset '{dataset_id}' was not found in this session.",
        )
    return record


@router.post(
    "",
    response_model=DatasetUploadResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload and validate one or more CSV datasets",
)
async def upload_datasets(
    files: list[UploadFile] = File(...),
    session: SessionRecord = Depends(verify_session_access),
    settings: Settings = Depends(get_app_settings),
    repo: DatasetRepository = Depends(get_dataset_repo),
    ingestion: CsvIngestionService = Depends(get_csv_ingestion_service),
    rel_detector: RelationshipDetector = Depends(get_relationship_detector),
    rel_repo: RelationshipRepository = Depends(get_relationship_repo),
) -> DatasetUploadResponse:
    if not files:
        raise AppError(status_code=400, code="INVALID_CSV", message="At least one CSV file is required.")

    existing = repo.count_by_session(session.id)
    if existing + len(files) > settings.max_files_per_session:
        raise AppError(
            status_code=400,
            code="SESSION_FILE_LIMIT_REACHED",
            message=(
                f"Upload of {len(files)} file(s) would exceed session limit of "
                f"{settings.max_files_per_session} dataset(s)."
            ),
        )

    uploaded: list[DatasetSummary] = []
    failed: list[UploadFailureItem] = []
    first_error: AppError | None = None

    for upload in files:
        try:
            summary = await ingestion.ingest_upload(session.id, upload)
            uploaded.append(summary)
        except AppError as exc:
            if first_error is None:
                first_error = exc
            failed.append(
                UploadFailureItem(
                    filename=upload.filename or "unknown.csv",
                    code=exc.code,
                    message=exc.message,
                )
            )
        finally:
            await upload.close()

    if not uploaded and first_error is not None:
        if len(failed) == 1:
            raise first_error
        raise AppError(
            status_code=first_error.status_code,
            code=first_error.code,
            message="All uploaded CSV files failed validation.",
            details={"failed": [item.model_dump() for item in failed]},
        )

    detected = await run_in_threadpool(rel_detector.detect_for_session, session.id)
    persisted_rels = rel_repo.replace_unconfirmed_for_session(session.id, detected)
    return DatasetUploadResponse(
        uploaded=uploaded,
        failed=failed,
        detected_relationships=[r.model_dump() for r in persisted_rels],
    )


@router.get("", response_model=DatasetListResponse, summary="List datasets in the active session")
def list_datasets(
    session: SessionRecord = Depends(verify_session_access),
    repo: DatasetRepository = Depends(get_dataset_repo),
) -> DatasetListResponse:
    records = repo.list_by_session(session.id)
    summaries = [repo.to_summary(rec, repo.get_columns(session.id, rec.id)) for rec in records]
    return DatasetListResponse(datasets=summaries)


@router.get(
    "/{dataset_id}",
    response_model=DatasetSummary,
    summary="Retrieve dataset details, schema, and sample preview",
)
def get_dataset(
    dataset_id: str,
    session: SessionRecord = Depends(verify_session_access),
    repo: DatasetRepository = Depends(get_dataset_repo),
    ingestion: CsvIngestionService = Depends(get_csv_ingestion_service),
) -> DatasetSummary:
    record = _get_session_dataset_or_404(repo, session.id, dataset_id)
    columns = repo.get_columns(session.id, record.id)
    preview = ingestion.get_preview(record, limit=25, offset=0)
    return repo.to_summary(record, columns, preview_rows=preview.rows)


@router.get(
    "/{dataset_id}/preview",
    response_model=DatasetPreviewResponse,
    summary="Retrieve paginated dataset row preview",
)
def get_dataset_preview(
    dataset_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: SessionRecord = Depends(verify_session_access),
    repo: DatasetRepository = Depends(get_dataset_repo),
    ingestion: CsvIngestionService = Depends(get_csv_ingestion_service),
) -> DatasetPreviewResponse:
    record = _get_session_dataset_or_404(repo, session.id, dataset_id)
    return ingestion.get_preview(record, limit=limit, offset=offset)


@router.get(
    "/{dataset_id}/schema",
    response_model=DatasetSchemaResponse,
    summary="Retrieve dataset inferred schema and identifier mapping",
)
def get_dataset_schema(
    dataset_id: str,
    session: SessionRecord = Depends(verify_session_access),
    repo: DatasetRepository = Depends(get_dataset_repo),
) -> DatasetSchemaResponse:
    record = _get_session_dataset_or_404(repo, session.id, dataset_id)
    columns = repo.get_columns(session.id, record.id)
    return DatasetSchemaResponse(
        dataset_id=record.id,
        table_name=record.table_name,
        original_filename=record.original_filename,
        columns=columns,
        identifier_mapping={c.original_name: c.column_name for c in columns},
    )


@router.get(
    "/{dataset_id}/profile",
    response_model=DatasetProfileResponse,
    summary="Retrieve dataset descriptive statistics profile",
)
def get_dataset_profile(
    dataset_id: str,
    session: SessionRecord = Depends(verify_session_access),
    repo: DatasetRepository = Depends(get_dataset_repo),
) -> DatasetProfileResponse:
    record = _get_session_dataset_or_404(repo, session.id, dataset_id)
    return repo.parse_profile(record)


@router.get(
    "/{dataset_id}/quality",
    response_model=DataQualityReport,
    summary="Retrieve deterministic data quality checks and score",
)
def get_dataset_quality(
    dataset_id: str,
    session: SessionRecord = Depends(verify_session_access),
    repo: DatasetRepository = Depends(get_dataset_repo),
) -> DataQualityReport:
    record = _get_session_dataset_or_404(repo, session.id, dataset_id)
    return repo.parse_quality_report(record)


@router.delete(
    "/{dataset_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a dataset, its file, dependent relationships, and cached results",
)
def delete_dataset(
    dataset_id: str,
    session: SessionRecord = Depends(verify_session_access),
    repo: DatasetRepository = Depends(get_dataset_repo),
    file_store: FileStore = Depends(get_file_store),
    conversation_repo: ConversationRepository = Depends(get_conversation_repo),
) -> Response:
    deleted = repo.delete(session.id, dataset_id)
    if deleted is None:
        raise AppError(
            status_code=404,
            code="DATASET_NOT_FOUND",
            message=f"Dataset '{dataset_id}' was not found in this session.",
        )
    conversation_repo.mark_dataset_deleted(session.id, dataset_id)
    file_store.delete_file(deleted.file_path)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
