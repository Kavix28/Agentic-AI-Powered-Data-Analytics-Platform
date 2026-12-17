"""Google Gemini LLM provider backed by the official google-genai SDK."""

from __future__ import annotations

from typing import TypeVar

import httpx2
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel

from app.providers.base import (
    BaseLLMProvider,
    LLMProviderError,
    LLMResponse,
    TokenUsage,
    validate_structured_json,
)

T = TypeVar("T", bound=BaseModel)


class GeminiProvider(BaseLLMProvider):
    """Gemini provider supporting structured JSON output and bounded error mapping."""

    provider_name = "gemini"

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        timeout_seconds: int = 30,
        max_retries: int = 2,
        max_output_tokens: int = 2048,
    ) -> None:
        super().__init__(
            model=model,
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
            max_output_tokens=max_output_tokens,
        )
        self._api_key = api_key.strip()

    def _build_client(self, *, timeout_seconds: int | None = None) -> genai.Client:
        effective_timeout_ms = max(1000, int((timeout_seconds or self.timeout_seconds) * 1000))
        return genai.Client(
            api_key=self._api_key,
            http_options=types.HttpOptions(timeout=effective_timeout_ms),
        )

    def _map_exception(self, exc: Exception) -> LLMProviderError:
        if isinstance(exc, LLMProviderError):
            return exc
        if isinstance(exc, (TimeoutError, httpx2.TimeoutException)):
            return LLMProviderError(
                status_code=504,
                code="LLM_TIMEOUT",
                message="Gemini request timed out.",
                provider=self.provider_name,
                retryable=True,
            )
        if isinstance(exc, httpx2.RequestError):
            return LLMProviderError(
                status_code=503,
                code="LLM_PROVIDER_UNAVAILABLE",
                message="Unable to reach Gemini API.",
                provider=self.provider_name,
                retryable=True,
            )
        if isinstance(exc, genai_errors.APIError):
            code = getattr(exc, "code", None)
            raw_msg = str(getattr(exc, "message", "") or "").lower()
            if code in (401, 403) or "api key" in raw_msg or "permission" in raw_msg:
                return LLMProviderError(
                    status_code=401,
                    code="LLM_INVALID_CREDENTIALS",
                    message="Gemini API credentials were rejected.",
                    provider=self.provider_name,
                    retryable=False,
                )
            if code == 404 or "not found" in raw_msg:
                return LLMProviderError(
                    status_code=400,
                    code="LLM_UNSUPPORTED_MODEL",
                    message=f"Configured Gemini model '{self.model}' is unavailable or unsupported.",
                    provider=self.provider_name,
                    retryable=False,
                )
            if code == 429:
                return LLMProviderError(
                    status_code=429,
                    code="LLM_RATE_LIMITED",
                    message="Gemini API rate limit reached.",
                    provider=self.provider_name,
                    retryable=True,
                )
            if code in (408, 504):
                return LLMProviderError(
                    status_code=504,
                    code="LLM_TIMEOUT",
                    message="Gemini request timed out.",
                    provider=self.provider_name,
                    retryable=True,
                )
            if code == 400 and ("token" in raw_msg or "context" in raw_msg or "length" in raw_msg):
                return LLMProviderError(
                    status_code=400,
                    code="LLM_CONTEXT_EXCEEDED",
                    message="Analytical prompt exceeded the Gemini context length limit.",
                    provider=self.provider_name,
                    retryable=False,
                )
            if code is not None and int(code) >= 500:
                return LLMProviderError(
                    status_code=503,
                    code="LLM_PROVIDER_UNAVAILABLE",
                    message="Gemini API returned a temporary upstream error.",
                    provider=self.provider_name,
                    retryable=True,
                )
            return LLMProviderError(
                status_code=502,
                code="LLM_PROVIDER_ERROR",
                message="Gemini API rejected the analytical request.",
                provider=self.provider_name,
                retryable=False,
            )
        return LLMProviderError(
            status_code=502,
            code="LLM_PROVIDER_ERROR",
            message="Unexpected failure communicating with Gemini.",
            provider=self.provider_name,
            retryable=False,
        )

    @staticmethod
    def _extract_usage(response: types.GenerateContentResponse) -> TokenUsage:
        usage = getattr(response, "usage_metadata", None)
        if usage is None:
            return TokenUsage()
        prompt = int(getattr(usage, "prompt_token_count", 0) or 0)
        comp = int(getattr(usage, "candidates_token_count", 0) or 0)
        total = int(getattr(usage, "total_token_count", 0) or (prompt + comp))
        return TokenUsage(prompt_tokens=prompt, completion_tokens=comp, total_tokens=total)

    def check_availability(self) -> tuple[bool, str | None]:
        if not self._api_key or not self.model:
            return False, "Missing GEMINI_API_KEY or GEMINI_MODEL configuration."
        try:
            client = self._build_client(timeout_seconds=5)
            client.models.get(model=self.model)
            return True, None
        except Exception as exc:
            mapped = self._map_exception(exc)
            return False, mapped.message

    def _generate_text_once(self, *, system_prompt: str, user_prompt: str) -> LLMResponse[BaseModel]:
        try:
            client = self._build_client()
            response = client.models.generate_content(
                model=self.model,
                contents=user_prompt,
                config=types.GenerateContentConfig(
                    system_instruction=system_prompt,
                    temperature=0.1,
                    max_output_tokens=self.max_output_tokens,
                ),
            )
        except Exception as exc:
            raise self._map_exception(exc) from exc

        text = str(getattr(response, "text", None) or "")
        return LLMResponse(text=text, usage=self._extract_usage(response))

    def _generate_structured_once(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema: type[T],
    ) -> LLMResponse[T]:
        try:
            client = self._build_client()
            response = client.models.generate_content(
                model=self.model,
                contents=user_prompt,
                config=types.GenerateContentConfig(
                    system_instruction=system_prompt,
                    temperature=0.1,
                    max_output_tokens=self.max_output_tokens,
                    response_mime_type="application/json",
                    response_schema=schema,
                ),
            )
        except Exception as exc:
            raise self._map_exception(exc) from exc

        text = str(getattr(response, "text", None) or "")
        if not text and isinstance(getattr(response, "parsed", None), schema):
            parsed = response.parsed  # type: ignore[assignment]
            text = parsed.model_dump_json()
        else:
            parsed = validate_structured_json(text, schema, self.provider_name)
        return LLMResponse(text=text, parsed=parsed, usage=self._extract_usage(response))
