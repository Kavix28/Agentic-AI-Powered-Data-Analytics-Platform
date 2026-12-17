"""Environment-driven LLM provider factory and safe status inspection."""

from __future__ import annotations

from app.core.config import Settings
from app.providers.base import BaseLLMProvider, LLMProviderError
from app.providers.gemini_provider import GeminiProvider
from app.providers.mock_provider import MockLLMProvider
from app.providers.ollama_provider import OllamaProvider
from app.providers.openai_provider import OpenAIProvider
from app.schemas.chat import ProviderStatusResponse


def create_llm_provider(settings: Settings) -> BaseLLMProvider:
    """Instantiate the configured LLM provider or raise a clear 503 configuration error."""
    status = settings.get_llm_status()
    if not status.configured:
        raise LLMProviderError(
            status_code=503,
            code="LLM_PROVIDER_NOT_CONFIGURED",
            message=f"Selected LLM provider '{status.provider}' is not configured.",
            provider=status.provider,
            retryable=False,
        )

    if settings.llm_provider == "mock":
        return MockLLMProvider(max_retries=settings.llm_max_retries)

    if settings.llm_provider == "gemini":
        assert settings.gemini_api_key is not None
        return GeminiProvider(
            api_key=settings.gemini_api_key.get_secret_value(),
            model=settings.gemini_model,
            timeout_seconds=settings.llm_timeout_seconds,
            max_retries=settings.llm_max_retries,
            max_output_tokens=settings.llm_max_output_tokens,
        )

    if settings.llm_provider == "openai":
        assert settings.openai_api_key is not None
        return OpenAIProvider(
            api_key=settings.openai_api_key.get_secret_value(),
            model=settings.openai_model,
            timeout_seconds=settings.llm_timeout_seconds,
            max_retries=settings.llm_max_retries,
            max_output_tokens=settings.llm_max_output_tokens,
        )

    return OllamaProvider(
        base_url=settings.ollama_base_url,
        model=settings.ollama_model,
        timeout_seconds=settings.llm_timeout_seconds,
        max_retries=settings.llm_max_retries,
        max_output_tokens=settings.llm_max_output_tokens,
    )


def _resolve_privacy_mode(settings: Settings) -> str:
    if settings.llm_provider in {"ollama", "mock"}:
        return "local"
    return "cloud_with_samples" if settings.llm_send_sample_values else "cloud_metadata_only"


def get_provider_status_summary(settings: Settings) -> ProviderStatusResponse:
    """Inspect active provider configuration and reachability without leaking secrets."""
    cfg_status = settings.get_llm_status()
    privacy_mode = _resolve_privacy_mode(settings)
    if not cfg_status.configured:
        return ProviderStatusResponse(
            provider=cfg_status.provider,
            model=cfg_status.model,
            configured=False,
            available=False,
            reason=cfg_status.reason,
            privacy_mode=privacy_mode,
        )

    try:
        provider = create_llm_provider(settings)
        available, reason = provider.check_availability()
    except LLMProviderError as exc:
        available, reason = False, exc.message

    return ProviderStatusResponse(
        provider=cfg_status.provider,
        model=cfg_status.model,
        configured=True,
        available=available,
        reason=reason,
        privacy_mode=privacy_mode,
    )
