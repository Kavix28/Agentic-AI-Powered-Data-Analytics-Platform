"""Shared pytest fixtures for Phase 1 backend tests."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


@pytest.fixture()
def test_settings(tmp_path: Path) -> Settings:
    """Create isolated per-test Settings without requiring external LLM credentials."""
    return Settings(
        app_env="test",
        log_level="INFO",
        database_path=tmp_path / "test_datalens.db",
        upload_dir=tmp_path / "uploads",
        llm_provider="gemini",
        gemini_api_key=None,
        gemini_model="",
        cors_origins=["http://localhost:5173"],
    )


@pytest.fixture()
def client(test_settings: Settings) -> Iterator[TestClient]:
    """FastAPI TestClient backed by app lifespan with temporary SQLite storage."""
    app = create_app(test_settings)
    with TestClient(app) as test_client:
        yield test_client
