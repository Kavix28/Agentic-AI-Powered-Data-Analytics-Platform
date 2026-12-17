"""API v1 router registration."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1.endpoints import (
    analysis,
    anomalies,
    chat,
    dashboards,
    datasets,
    forecast,
    health,
    providers,
    quality,
    relationships,
    reports,
    sessions,
)

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(health.router)
api_v1_router.include_router(providers.router)
api_v1_router.include_router(sessions.router)
api_v1_router.include_router(datasets.router)
api_v1_router.include_router(relationships.router)
api_v1_router.include_router(dashboards.router)
api_v1_router.include_router(reports.router)
api_v1_router.include_router(quality.router)
api_v1_router.include_router(forecast.router)
api_v1_router.include_router(analysis.router)
api_v1_router.include_router(anomalies.router)
api_v1_router.include_router(chat.router)
