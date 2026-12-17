"""Abstract LLM provider interface, typed responses, error mapping, and bounded retries."""

from __future__ import annotations

import logging
import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from app.core.exceptions import AppError

logger = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)


@dataclass(frozen=True, slots=True)
class TokenUsage:
    """Provider token counters."""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


@dataclass(frozen=True, slots=True)
class LLMResponse[T: BaseModel]:
    """Normalized LLM generation output."""

    text: str
    parsed: T | None = None
    provider: str = ""
    model: str = ""
    usage: TokenUsage = field(default_factory=TokenUsage)
    latency_ms: int = 0


class LLMProviderError(AppError):
    """Structured LLM provider error carrying retryability flag without leaking secrets."""

    def __init__(
        self,
        *,
        status_code: int,
        code: str,
        message: str,
        provider: str,
        retryable: bool = False,
    ) -> None:
        super().__init__(
            status_code=status_code,
            code=code,
            message=message,
            details={"provider": provider},
        )
        self.provider = provider
        self.retryable = retryable


def extract_json_payload(raw_text: str) -> str:
    """Extract clean JSON text when a model wraps output in markdown code fences."""
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    return cleaned


def validate_structured_json[T: BaseModel](raw_text: str, schema: type[T], provider: str) -> T:
    """Strictly parse untrusted LLM text against a Pydantic v2 schema."""
    candidate = extract_json_payload(raw_text)
    try:
        return schema.model_validate_json(candidate)
    except ValidationError as exc:
        raise LLMProviderError(
            status_code=502,
            code="LLM_INVALID_OUTPUT",
            message=f"Provider '{provider}' returned structured output failing schema validation.",
            provider=provider,
            retryable=True,
        ) from exc


class BaseLLMProvider(ABC):
    """Common interface for Gemini, OpenAI, Ollama, and deterministic Mock providers."""

    provider_name: str

    def __init__(
        self,
        *,
        model: str,
        timeout_seconds: int = 30,
        max_retries: int = 2,
        max_output_tokens: int = 2048,
    ) -> None:
        self.model = model
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self.max_output_tokens = max_output_tokens

    @abstractmethod
    def check_availability(self) -> tuple[bool, str | None]:
        """Verify provider readiness without exposing credentials."""

    @abstractmethod
    def _generate_text_once(self, *, system_prompt: str, user_prompt: str) -> LLMResponse[BaseModel]:
        """Execute one text-generation attempt."""

    @abstractmethod
    def _generate_structured_once(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema: type[T],
    ) -> LLMResponse[T]:
        """Execute one structured JSON-generation attempt."""

    def generate_text(self, *, system_prompt: str, user_prompt: str) -> LLMResponse[BaseModel]:
        return self._run_with_retries(
            lambda: self._generate_text_once(system_prompt=system_prompt, user_prompt=user_prompt)
        )

    def generate_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema: type[T],
    ) -> LLMResponse[T]:
        return self._run_with_retries(
            lambda: self._generate_structured_once(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                schema=schema,
            )
        )

    def _run_with_retries(self, fn: Callable[[], LLMResponse[T]]) -> LLMResponse[T]:
        attempts = max(1, self.max_retries + 1)
        last_error: LLMProviderError | None = None
        for attempt in range(attempts):
            started = time.perf_counter()
            try:
                res = fn()
                elapsed = round((time.perf_counter() - started) * 1000)
                return LLMResponse(
                    text=res.text,
                    parsed=res.parsed,
                    provider=self.provider_name,
                    model=self.model,
                    usage=res.usage,
                    latency_ms=res.latency_ms or elapsed,
                )
            except LLMProviderError as exc:
                last_error = exc
                if not exc.retryable or attempt >= attempts - 1:
                    raise
                backoff = min(2.0, 0.25 * (2**attempt))
                logger.warning(
                    "Transient LLM provider failure; retrying",
                    extra={
                        "provider": self.provider_name,
                        "error_code": exc.code,
                        "attempt": attempt + 1,
                        "max_attempts": attempts,
                    },
                )
                time.sleep(backoff)
        assert last_error is not None
        raise last_error
