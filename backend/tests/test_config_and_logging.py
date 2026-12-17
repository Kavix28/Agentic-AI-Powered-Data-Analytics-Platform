"""Tests for configuration validation and structured JSON secret-redacting logging."""

from __future__ import annotations

import json
import logging

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.core.logging import JsonFormatter, redact_text, request_id_ctx


def test_settings_allows_startup_without_llm_keys(tmp_path) -> None:
    settings = Settings(
        database_path=tmp_path / "db.sqlite",
        upload_dir=tmp_path / "uploads",
        llm_provider="gemini",
        gemini_api_key=None,
        gemini_model="",
    )
    status = settings.get_llm_status()
    assert status.provider == "gemini"
    assert status.configured is False
    assert "GEMINI_API_KEY" in (status.reason or "")
    assert "GEMINI_MODEL" in (status.reason or "")


def test_settings_reports_configured_when_provider_key_and_model_present(tmp_path) -> None:
    settings = Settings(
        database_path=tmp_path / "db.sqlite",
        upload_dir=tmp_path / "uploads",
        llm_provider="openai",
        openai_api_key="sk-testsecretvalue1234567890",
        openai_model="gpt-4.1-mini",
    )
    status = settings.get_llm_status()
    assert status.configured is True
    assert status.model == "gpt-4.1-mini"
    assert status.reason is None


def test_settings_rejects_invalid_limits(tmp_path) -> None:
    with pytest.raises(ValidationError):
        Settings(
            database_path=tmp_path / "db.sqlite",
            upload_dir=tmp_path / "uploads",
            max_upload_size_mb=0,
        )


def test_json_formatter_redacts_secrets_and_includes_request_id() -> None:
    formatter = JsonFormatter()
    token = request_id_ctx.set("req_test123")
    try:
        record = logging.LogRecord(
            name="test.logger",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="Calling provider with key AIzaSyFakeSecretToken1234567890123 and Bearer abc.def.ghi",
            args=(),
            exc_info=None,
        )
        record.api_key = "sk-shouldneverappear123456"
        formatted = json.loads(formatter.format(record))
    finally:
        request_id_ctx.reset(token)

    assert formatted["request_id"] == "req_test123"
    assert formatted["api_key"] == "[REDACTED]"
    assert "AIzaSy" not in formatted["message"]
    assert "abc.def.ghi" not in formatted["message"]
    assert "[REDACTED_GEMINI_KEY]" in formatted["message"]
    assert "Bearer [REDACTED]" in formatted["message"]


def test_redact_text_masks_inline_tokens() -> None:
    masked = redact_text(
        "api_key=supersecret123 sk-1234567890abcdef1234 /api/v1/sessions/sess_abcdef1234567890"
    )
    assert "supersecret123" not in masked
    assert "sk-1234567890abcdef1234" not in masked
    assert "sess_abcdef1234567890" not in masked
    assert "sess_[REDACTED]" in masked


def test_configure_logging_disables_unredacted_uvicorn_access() -> None:
    from app.core.logging import configure_logging

    configure_logging("INFO")
    uvicorn_access = logging.getLogger("uvicorn.access")
    assert uvicorn_access.disabled is True
    assert uvicorn_access.handlers == []


def test_settings_mock_provider_requires_explicit_opt_in(tmp_path) -> None:
    locked = Settings(
        database_path=tmp_path / "db.sqlite",
        upload_dir=tmp_path / "uploads",
        llm_provider="mock",
        llm_allow_mock_provider=False,
    )
    locked_status = locked.get_llm_status()
    assert locked_status.configured is False
    assert "LLM_ALLOW_MOCK_PROVIDER" in (locked_status.reason or "")
    assert locked.llm_send_sample_values is False

    enabled = Settings(
        database_path=tmp_path / "db.sqlite",
        upload_dir=tmp_path / "uploads",
        llm_provider="mock",
        llm_allow_mock_provider=True,
    )
    assert enabled.get_llm_status().configured is True


def test_production_security_defaults_and_insecure_flag_blocks(tmp_path) -> None:
    defaults = Settings(
        database_path=tmp_path / "db.sqlite",
        upload_dir=tmp_path / "uploads",
    )
    assert defaults.require_session_token is True

    # Production with valid non-wildcard CORS, session tokens enabled, and mock disabled succeeds
    prod_ok = Settings(
        app_env="production",
        database_path=tmp_path / "db.sqlite",
        upload_dir=tmp_path / "uploads",
        require_session_token=True,
        llm_provider="ollama",
        llm_allow_mock_provider=False,
        cors_origins=["http://localhost:3000"],
    )
    assert prod_ok.require_session_token is True

    with pytest.raises(ValidationError, match="REQUIRE_SESSION_TOKEN=false"):
        Settings(
            app_env="production",
            database_path=tmp_path / "db.sqlite",
            upload_dir=tmp_path / "uploads",
            require_session_token=False,
        )

    with pytest.raises(ValidationError, match="MockLLMProvider"):
        Settings(
            app_env="production",
            database_path=tmp_path / "db.sqlite",
            upload_dir=tmp_path / "uploads",
            llm_provider="mock",
            llm_allow_mock_provider=True,
        )

    with pytest.raises(ValidationError, match="Wildcard CORS"):
        Settings(
            app_env="production",
            database_path=tmp_path / "db.sqlite",
            upload_dir=tmp_path / "uploads",
            cors_origins=["*"],
        )
