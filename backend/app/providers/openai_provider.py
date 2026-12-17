"""OpenAI LLM provider backed by the official OpenAI Python SDK."""

from __future__ import annotations

from typing import TypeVar

import openai
from pydantic import BaseModel

from app.providers.base import (
    BaseLLMProvider,
    LLMProviderError,
    LLMResponse,
    TokenUsage,
    validate_structured_json,
)

T = TypeVar("T", bound=BaseModel)


class OpenAIProvider(BaseLLMProvider):
    """OpenAI provider supporting strict Pydantic outputs and sanitized error mapping."""

    provider_name = "openai"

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

    def _build_client(self, *, timeout_seconds: int | None = None) -> openai.OpenAI:
        return openai.OpenAI(
            api_key=self._api_key,
            timeout=float(timeout_seconds or self.timeout_seconds),
            max_retries=0,
        )

    def _map_exception(self, exc: Exception) -> LLMProviderError:
        if isinstance(exc, LLMProviderError):
            return exc
        if isinstance(exc, openai.AuthenticationError):
            return LLMProviderError(
                status_code=401,
                code="LLM_INVALID_CREDENTIALS",
                message="OpenAI API credentials were rejected.",
                provider=self.provider_name,
                retryable=False,
            )
        if isinstance(exc, openai.PermissionDeniedError):
            return LLMProviderError(
                status_code=403,
                code="LLM_INVALID_CREDENTIALS",
                message="OpenAI API access was denied for this project or model.",
                provider=self.provider_name,
                retryable=False,
            )
        if isinstance(exc, openai.NotFoundError):
            return LLMProviderError(
                status_code=400,
                code="LLM_UNSUPPORTED_MODEL",
                message=f"Configured OpenAI model '{self.model}' was not found.",
                provider=self.provider_name,
                retryable=False,
            )
        if isinstance(exc, openai.RateLimitError):
            return LLMProviderError(
                status_code=429,
                code="LLM_RATE_LIMITED",
                message="OpenAI API rate limit reached.",
                provider=self.provider_name,
                retryable=True,
            )
        if isinstance(exc, openai.APITimeoutError):
            return LLMProviderError(
                status_code=504,
                code="LLM_TIMEOUT",
                message="OpenAI request timed out.",
                provider=self.provider_name,
                retryable=True,
            )
        if isinstance(exc, openai.LengthFinishReasonError):
            return LLMProviderError(
                status_code=400,
                code="LLM_CONTEXT_EXCEEDED",
                message="OpenAI response exceeded the configured token limit.",
                provider=self.provider_name,
                retryable=False,
            )
        if isinstance(exc, openai.BadRequestError):
            msg = str(exc).lower()
            if "context" in msg or "maximum context length" in msg or "too many tokens" in msg:
                return LLMProviderError(
                    status_code=400,
                    code="LLM_CONTEXT_EXCEEDED",
                    message="Analytical prompt exceeded the OpenAI context length limit.",
                    provider=self.provider_name,
                    retryable=False,
                )
            return LLMProviderError(
                status_code=400,
                code="LLM_INVALID_REQUEST",
                message="OpenAI rejected the analytical request.",
                provider=self.provider_name,
                retryable=False,
            )
        if isinstance(exc, (openai.APIConnectionError, openai.InternalServerError)):
            return LLMProviderError(
                status_code=503,
                code="LLM_PROVIDER_UNAVAILABLE",
                message="OpenAI service is temporarily unavailable.",
                provider=self.provider_name,
                retryable=True,
            )
        return LLMProviderError(
            status_code=502,
            code="LLM_PROVIDER_ERROR",
            message="Unexpected failure communicating with OpenAI.",
            provider=self.provider_name,
            retryable=False,
        )

    @staticmethod
    def _extract_usage(response: object) -> TokenUsage:
        usage = getattr(response, "usage", None)
        if usage is None:
            return TokenUsage()
        prompt = int(getattr(usage, "prompt_tokens", 0) or 0)
        comp = int(getattr(usage, "completion_tokens", 0) or 0)
        total = int(getattr(usage, "total_tokens", 0) or (prompt + comp))
        return TokenUsage(prompt_tokens=prompt, completion_tokens=comp, total_tokens=total)

    def check_availability(self) -> tuple[bool, str | None]:
        if not self._api_key or not self.model:
            return False, "Missing OPENAI_API_KEY or OPENAI_MODEL configuration."
        try:
            client = self._build_client(timeout_seconds=5)
            client.models.retrieve(self.model)
            return True, None
        except Exception as exc:
            mapped = self._map_exception(exc)
            return False, mapped.message

    def _generate_text_once(self, *, system_prompt: str, user_prompt: str) -> LLMResponse[BaseModel]:
        try:
            client = self._build_client()
            resp = client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0.1,
                max_completion_tokens=self.max_output_tokens,
            )
        except Exception as exc:
            raise self._map_exception(exc) from exc

        text = str(resp.choices[0].message.content or "") if resp.choices else ""
        return LLMResponse(text=text, usage=self._extract_usage(resp))

    def _generate_structured_once(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema: type[T],
    ) -> LLMResponse[T]:
        try:
            client = self._build_client()
            resp = client.chat.completions.parse(
                model=self.model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                response_format=schema,
                temperature=0.1,
                max_completion_tokens=self.max_output_tokens,
            )
        except Exception as exc:
            raise self._map_exception(exc) from exc

        if not resp.choices:
            raise LLMProviderError(
                status_code=502,
                code="LLM_INVALID_OUTPUT",
                message="OpenAI returned no completion choices.",
                provider=self.provider_name,
                retryable=True,
            )

        message = resp.choices[0].message
        if getattr(message, "refusal", None):
            raise LLMProviderError(
                status_code=502,
                code="LLM_INVALID_OUTPUT",
                message="OpenAI refused to produce structured analytical output.",
                provider=self.provider_name,
                retryable=False,
            )

        text = str(getattr(message, "content", None) or "")
        parsed_obj = getattr(message, "parsed", None)
        if isinstance(parsed_obj, schema):
            text = text or parsed_obj.model_dump_json()
            return LLMResponse(text=text, parsed=parsed_obj, usage=self._extract_usage(resp))

        parsed = validate_structured_json(text, schema, self.provider_name)
        return LLMResponse(text=text, parsed=parsed, usage=self._extract_usage(resp))
