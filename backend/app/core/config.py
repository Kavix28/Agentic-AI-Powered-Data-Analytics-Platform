"""Centralized environment-based application configuration (Pydantic v2)."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


@dataclass(frozen=True, slots=True)
class LLMProviderStatus:
    """Non-sensitive provider readiness metadata safe to expose via /health."""

    provider: str
    model: str | None
    configured: bool
    reason: str | None = None


class Settings(BaseSettings):
    """Validated runtime settings loaded from environment variables or .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "DataLens AI"
    app_env: Literal["development", "test", "production"] = "development"
    app_host: str = "127.0.0.1"
    app_port: int = Field(default=8000, ge=1, le=65535)
    app_version: str = "0.1.0"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"

    database_path: Path = Path("./data/datalens.db")
    upload_dir: Path = Path("./data/uploads")

    llm_provider: Literal["gemini", "openai", "ollama", "mock"] = "gemini"
    llm_timeout_seconds: int = Field(default=30, ge=1, le=300)
    llm_max_retries: int = Field(default=2, ge=0, le=5)
    llm_max_output_tokens: int = Field(default=2048, ge=128, le=16384)
    llm_allow_mock_provider: bool = False
    llm_send_sample_values: bool = False

    gemini_api_key: SecretStr | None = None
    gemini_model: str = ""

    openai_api_key: SecretStr | None = None
    openai_model: str = ""

    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = ""

    max_upload_size_mb: int = Field(default=25, ge=1, le=200)
    max_files_per_session: int = Field(default=10, ge=1, le=50)
    max_upload_rows: int = Field(default=250_000, ge=100, le=2_000_000)
    max_upload_columns: int = Field(default=200, ge=1, le=1000)
    max_query_rows: int = Field(default=1000, ge=1, le=10_000)
    query_timeout_seconds: int = Field(default=15, ge=1, le=120)
    duckdb_memory_limit: str = "512MB"
    duckdb_threads: int = Field(default=2, ge=1, le=16)
    max_sql_retries: int = Field(default=2, ge=0, le=5)
    session_ttl_hours: int = Field(default=24, ge=1, le=720)
    require_session_token: bool = True

    # Phase 5 cache, workbench, report, and forecasting bounds
    cache_enabled: bool = True
    cache_ttl_seconds: int = Field(default=3600, ge=60, le=86_400)
    cache_max_entries: int = Field(default=200, ge=10, le=5000)
    cache_max_bytes: int = Field(default=20_971_520, ge=65_536, le=209_715_200)
    max_dashboard_widgets: int = Field(default=10, ge=2, le=20)
    max_dashboard_queries: int = Field(default=10, ge=2, le=20)
    max_report_rows: int = Field(default=500, ge=10, le=5000)
    max_report_charts: int = Field(default=6, ge=1, le=12)
    max_report_bytes: int = Field(default=10_485_760, ge=100_000, le=52_428_800)
    max_join_preview_rows: int = Field(default=25, ge=5, le=200)
    max_forecast_horizon: int = Field(default=24, ge=1, le=60)

    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])

    @field_validator("log_level", mode="before")
    @classmethod
    def _normalize_log_level(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip().upper()
        return value

    @field_validator("llm_provider", mode="before")
    @classmethod
    def _normalize_provider(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip().lower()
        return value

    @field_validator("gemini_model", "openai_model", "ollama_model", "ollama_base_url", mode="before")
    @classmethod
    def _strip_strings(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _parse_cors_origins(cls, value: object) -> object:
        if isinstance(value, str):
            raw = value.strip()
            if raw and not raw.startswith("["):
                return [item.strip() for item in raw.split(",") if item.strip()]
        return value

    @model_validator(mode="after")
    def _enforce_production_security(self) -> Settings:
        """Block insecure compatibility flags and wildcard CORS when running in production."""
        if self.app_env == "production":
            if not self.require_session_token:
                raise ValueError("REQUIRE_SESSION_TOKEN=false is forbidden when APP_ENV=production.")
            if self.llm_allow_mock_provider or self.llm_provider == "mock":
                raise ValueError("MockLLMProvider is forbidden when APP_ENV=production.")
            if any("*" in origin for origin in self.cors_origins):
                raise ValueError("Wildcard CORS origins are forbidden when APP_ENV=production.")
        return self

    def get_llm_status(self) -> LLMProviderStatus:
        """Inspect active LLM provider readiness without exposing secrets."""
        if self.llm_provider == "mock":
            if not self.llm_allow_mock_provider:
                return LLMProviderStatus(
                    provider="mock",
                    model="deterministic-mock",
                    configured=False,
                    reason="MockLLMProvider requires LLM_ALLOW_MOCK_PROVIDER=true.",
                )
            return LLMProviderStatus(provider="mock", model="deterministic-mock", configured=True)

        if self.llm_provider == "gemini":
            key = self.gemini_api_key.get_secret_value().strip() if self.gemini_api_key else ""
            model = self.gemini_model or None
            if not key or not model:
                missing = [
                    name
                    for name, present in (("GEMINI_API_KEY", bool(key)), ("GEMINI_MODEL", bool(model)))
                    if not present
                ]
                return LLMProviderStatus(
                    provider="gemini",
                    model=model,
                    configured=False,
                    reason=f"Missing required environment configuration: {', '.join(missing)}",
                )
            return LLMProviderStatus(provider="gemini", model=model, configured=True)

        if self.llm_provider == "openai":
            key = self.openai_api_key.get_secret_value().strip() if self.openai_api_key else ""
            model = self.openai_model or None
            if not key or not model:
                missing = [
                    name
                    for name, present in (("OPENAI_API_KEY", bool(key)), ("OPENAI_MODEL", bool(model)))
                    if not present
                ]
                return LLMProviderStatus(
                    provider="openai",
                    model=model,
                    configured=False,
                    reason=f"Missing required environment configuration: {', '.join(missing)}",
                )
            return LLMProviderStatus(provider="openai", model=model, configured=True)

        model = self.ollama_model or None
        if not self.ollama_base_url or not model:
            missing = [
                name
                for name, present in (
                    ("OLLAMA_BASE_URL", bool(self.ollama_base_url)),
                    ("OLLAMA_MODEL", bool(model)),
                )
                if not present
            ]
            return LLMProviderStatus(
                provider="ollama",
                model=model,
                configured=False,
                reason=f"Missing required environment configuration: {', '.join(missing)}",
            )
        return LLMProviderStatus(provider="ollama", model=model, configured=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached runtime Settings instance."""
    return Settings()
