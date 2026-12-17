"""Non-sensitive LLM provider configuration and live availability status endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from starlette.concurrency import run_in_threadpool

from app.api.deps import get_app_settings
from app.core.config import Settings
from app.providers.factory import get_provider_status_summary
from app.schemas.chat import ProviderStatusResponse

router = APIRouter(prefix="/providers", tags=["providers"])


@router.get(
    "/status",
    response_model=ProviderStatusResponse,
    summary="Check active LLM provider configuration and availability without exposing secrets",
)
async def get_providers_status(
    settings: Settings = Depends(get_app_settings),
) -> ProviderStatusResponse:
    return await run_in_threadpool(get_provider_status_summary, settings)
