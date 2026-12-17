"""Tests for LLM provider factory, privacy modes, error mapping, retries, and mocking."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx
import httpx2
import openai
import pytest
from google.genai import errors as genai_errors
from pydantic import BaseModel

from app.core.config import Settings
from app.providers.base import LLMProviderError, validate_structured_json
from app.providers.factory import create_llm_provider, get_provider_status_summary
from app.providers.gemini_provider import GeminiProvider
from app.providers.mock_provider import MockLLMProvider
from app.providers.ollama_provider import OllamaProvider
from app.providers.openai_provider import OpenAIProvider


class _TinySchema(BaseModel):
    metric: str
    top_k: int


def _base_settings(tmp_path: Path, **overrides) -> Settings:
    return Settings(
        database_path=tmp_path / "test.db",
        upload_dir=tmp_path / "uploads",
        **overrides,
    )


def test_factory_selection_missing_credentials_and_mock_gating(tmp_path: Path) -> None:
    # Unconfigured Gemini raises 503
    gemini_missing = _base_settings(tmp_path, llm_provider="gemini", gemini_api_key=None, gemini_model="")
    with pytest.raises(LLMProviderError) as exc_info:
        create_llm_provider(gemini_missing)
    assert exc_info.value.status_code == 503
    assert exc_info.value.code == "LLM_PROVIDER_NOT_CONFIGURED"

    # Mock provider blocked unless explicitly enabled
    mock_locked = _base_settings(tmp_path, llm_provider="mock", llm_allow_mock_provider=False)
    with pytest.raises(LLMProviderError) as mock_exc:
        create_llm_provider(mock_locked)
    assert mock_exc.value.code == "LLM_PROVIDER_NOT_CONFIGURED"

    mock_ok = _base_settings(tmp_path, llm_provider="mock", llm_allow_mock_provider=True)
    assert isinstance(create_llm_provider(mock_ok), MockLLMProvider)

    gem_ok = _base_settings(
        tmp_path,
        llm_provider="gemini",
        gemini_api_key="AIzaSyFakeKeyValue12345",
        gemini_model="gemini-2.5-flash",
    )
    assert isinstance(create_llm_provider(gem_ok), GeminiProvider)

    oai_ok = _base_settings(
        tmp_path,
        llm_provider="openai",
        openai_api_key="sk-fakekeyvalue12345",
        openai_model="gpt-4.1-mini",
    )
    assert isinstance(create_llm_provider(oai_ok), OpenAIProvider)

    oll_ok = _base_settings(
        tmp_path,
        llm_provider="ollama",
        ollama_base_url="http://localhost:11434",
        ollama_model="qwen2.5:7b",
    )
    assert isinstance(create_llm_provider(oll_ok), OllamaProvider)


def test_provider_status_summary_privacy_and_secret_redaction(tmp_path: Path) -> None:
    unconf = _base_settings(tmp_path, llm_provider="gemini", llm_api_key=None)
    st1 = get_provider_status_summary(unconf)
    assert st1.configured is False
    assert st1.available is False
    assert st1.privacy_mode == "cloud_metadata_only"

    with_samples = _base_settings(
        tmp_path,
        llm_provider="openai",
        openai_api_key="sk-secret-do-not-expose",
        openai_model="gpt-4.1-mini",
        llm_send_sample_values=True,
    )
    with patch.object(OpenAIProvider, "check_availability", return_value=(True, None)):
        st2 = get_provider_status_summary(with_samples)
    assert st2.configured is True
    assert st2.available is True
    assert st2.privacy_mode == "cloud_with_samples"
    assert "sk-secret" not in st2.model_dump_json()

    local_mock = _base_settings(tmp_path, llm_provider="mock", llm_allow_mock_provider=True)
    st3 = get_provider_status_summary(local_mock)
    assert st3.privacy_mode == "local"
    assert st3.available is True


def test_structured_json_validation_and_code_fence_unwrapping() -> None:
    fenced = '```json\n{"metric": "revenue", "top_k": 5}\n```'
    parsed = validate_structured_json(fenced, _TinySchema, "gemini")
    assert parsed.metric == "revenue"
    assert parsed.top_k == 5

    with pytest.raises(LLMProviderError) as exc_info:
        validate_structured_json('{"metric": 123}', _TinySchema, "gemini")
    assert exc_info.value.code == "LLM_INVALID_OUTPUT"
    assert exc_info.value.retryable is True


def test_bounded_retries_and_no_retry_on_auth_errors() -> None:
    # Transient rate-limit error recovers before exhausting max_retries=2
    calls = {"count": 0}

    def transient_then_ok() -> _TinySchema | None:
        return None

    provider = MockLLMProvider(
        max_retries=2,
        scripted_structured=[
            LLMProviderError(
                status_code=429,
                code="LLM_RATE_LIMITED",
                message="Rate limit",
                provider="mock",
                retryable=True,
            ),
            _TinySchema(metric="profit", top_k=3),
        ],
    )
    with patch("app.providers.base.time.sleep") as sleep_mock:
        res = provider.generate_structured(system_prompt="sys", user_prompt="usr", schema=_TinySchema)
    assert res.parsed is not None
    assert res.parsed.metric == "profit"
    assert sleep_mock.call_count == 1
    assert calls["count"] == 0 and transient_then_ok() is None

    # Non-retryable auth failure fails immediately without sleeping or retrying
    auth_provider = MockLLMProvider(
        max_retries=3,
        scripted_structured=[
            LLMProviderError(
                status_code=401,
                code="LLM_INVALID_CREDENTIALS",
                message="Bad key",
                provider="mock",
                retryable=False,
            ),
            _TinySchema(metric="revenue", top_k=1),
        ],
    )
    with (
        patch("app.providers.base.time.sleep") as sleep_mock,
        pytest.raises(LLMProviderError) as exc_info,
    ):
        auth_provider.generate_structured(system_prompt="sys", user_prompt="usr", schema=_TinySchema)
    assert exc_info.value.code == "LLM_INVALID_CREDENTIALS"
    assert sleep_mock.call_count == 0


def test_gemini_provider_sdk_success_and_error_mapping() -> None:
    provider = GeminiProvider(api_key="AIzaFakeKey123", model="gemini-2.5-flash", max_retries=1)

    fake_resp = SimpleNamespace(
        text='{"metric": "revenue", "top_k": 5}',
        parsed=None,
        usage_metadata=SimpleNamespace(
            prompt_token_count=15, candidates_token_count=10, total_token_count=25
        ),
    )
    fake_client = MagicMock()
    fake_client.models.generate_content.return_value = fake_resp
    with patch.object(provider, "_build_client", return_value=fake_client):
        res = provider.generate_structured(system_prompt="sys", user_prompt="usr", schema=_TinySchema)
    assert res.parsed == _TinySchema(metric="revenue", top_k=5)
    assert res.usage.total_tokens == 25

    # Error mapping for timeout & APIError codes
    timeout_err = provider._map_exception(httpx2.ReadTimeout("timed out"))
    assert timeout_err.code == "LLM_TIMEOUT"
    assert timeout_err.retryable is True

    auth_err = provider._map_exception(genai_errors.APIError(401, {"error": {"message": "API key invalid"}}))
    assert auth_err.code == "LLM_INVALID_CREDENTIALS"
    assert auth_err.retryable is False

    rate_err = provider._map_exception(genai_errors.APIError(429, {"error": {"message": "Quota exceeded"}}))
    assert rate_err.code == "LLM_RATE_LIMITED"
    assert rate_err.retryable is True


def test_openai_provider_sdk_success_and_error_mapping() -> None:
    provider = OpenAIProvider(api_key="sk-fake-key", model="gpt-4.1-mini", max_retries=1)
    parsed_obj = _TinySchema(metric="profit", top_k=4)
    fake_resp = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content="", parsed=parsed_obj, refusal=None))],
        usage=SimpleNamespace(prompt_tokens=20, completion_tokens=15, total_tokens=35),
    )
    fake_client = MagicMock()
    fake_client.chat.completions.parse.return_value = fake_resp
    with patch.object(provider, "_build_client", return_value=fake_client):
        res = provider.generate_structured(system_prompt="sys", user_prompt="usr", schema=_TinySchema)
    assert res.parsed == parsed_obj
    assert res.usage.total_tokens == 35

    req = httpx.Request("POST", "https://api.openai.com/v1/chat/completions")
    resp_401 = httpx.Response(401, request=req)
    auth_err = provider._map_exception(
        openai.AuthenticationError("Incorrect API key sk-secret", response=resp_401, body=None)
    )
    assert auth_err.code == "LLM_INVALID_CREDENTIALS"
    assert auth_err.retryable is False
    assert "sk-secret" not in auth_err.message

    rate_err = provider._map_exception(
        openai.RateLimitError("Too many requests", response=httpx.Response(429, request=req), body=None)
    )
    assert rate_err.code == "LLM_RATE_LIMITED"
    assert rate_err.retryable is True

    to_err = provider._map_exception(openai.APITimeoutError(request=req))
    assert to_err.code == "LLM_TIMEOUT"
    assert to_err.retryable is True


def test_ollama_provider_mocked_http_lifecycle() -> None:
    provider = OllamaProvider(
        base_url="http://localhost:11434",
        model="qwen2.5:7b",
        timeout_seconds=10,
        max_retries=1,
    )

    mock_tags = MagicMock()
    mock_tags.status_code = 200
    mock_tags.json.return_value = {"models": [{"name": "qwen2.5:7b"}]}

    mock_chat = MagicMock()
    mock_chat.status_code = 200
    mock_chat.json.return_value = {
        "message": {"content": '{"metric": "quantity", "top_k": 10}'},
        "prompt_eval_count": 11,
        "eval_count": 9,
    }

    with patch("app.providers.ollama_provider.httpx.Client") as client_cls:
        client_inst = client_cls.return_value.__enter__.return_value
        client_inst.get.return_value = mock_tags
        avail, reason = provider.check_availability()
        assert avail is True
        assert reason is None

        client_inst.post.return_value = mock_chat
        res = provider.generate_structured(system_prompt="s", user_prompt="u", schema=_TinySchema)
        assert res.parsed == _TinySchema(metric="quantity", top_k=10)
        assert res.usage.total_tokens == 20
        assert client_inst.post.call_args.kwargs["json"]["think"] is False
        assert client_inst.post.call_args.kwargs["json"]["options"]["num_ctx"] == 8192

        # Simulate Ollama 400 context window error -> LLM_CONTEXT_EXCEEDED
        ctx_err = MagicMock(status_code=400, text='{"error":"prompt exceeds context length"}')
        ctx_err.json.return_value = {"error": "prompt exceeds context length"}
        client_inst.post.side_effect = [ctx_err]
        with pytest.raises(LLMProviderError) as ctx_exc:
            provider.generate_text(system_prompt="s", user_prompt="u")
        assert ctx_exc.value.code == "LLM_CONTEXT_EXCEEDED"
        assert ctx_exc.value.retryable is False

        # Simulate non-thinking Ollama returning 400 on 'think' -> fallback retries without 'think'
        bad_think = MagicMock(status_code=400, text='{"error":"model does not support think"}')
        client_inst.post.side_effect = [bad_think, mock_chat]
        fallback_res = provider.generate_structured(system_prompt="s", user_prompt="u", schema=_TinySchema)
        assert fallback_res.parsed == _TinySchema(metric="quantity", top_k=10)
        assert "think" not in client_inst.post.call_args_list[-1].kwargs["json"]
        client_inst.post.side_effect = None

        # Simulate timeout
        client_inst.post.side_effect = httpx.ReadTimeout("timeout")
        with patch("app.providers.base.time.sleep"), pytest.raises(LLMProviderError) as exc_info:
            provider.generate_text(system_prompt="s", user_prompt="u")
        assert exc_info.value.code == "LLM_TIMEOUT"
