"""Local Ollama LLM provider backed by HTTPX REST API."""

from __future__ import annotations

from typing import TypeVar

import httpx
from pydantic import BaseModel

from app.providers.base import (
    BaseLLMProvider,
    LLMProviderError,
    LLMResponse,
    TokenUsage,
    validate_structured_json,
)

T = TypeVar("T", bound=BaseModel)


class OllamaProvider(BaseLLMProvider):
    """Connects to a local or Docker Ollama instance via /api/chat."""

    provider_name = "ollama"

    def __init__(
        self,
        *,
        base_url: str,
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
        self._base_url = base_url.rstrip("/")

    def check_availability(self) -> tuple[bool, str | None]:
        if not self._base_url or not self.model:
            return False, "Missing OLLAMA_BASE_URL or OLLAMA_MODEL configuration."
        try:
            with httpx.Client(timeout=5.0) as client:
                resp = client.get(f"{self._base_url}/api/tags")
                if resp.status_code != 200:
                    return False, f"Ollama returned HTTP {resp.status_code} on /api/tags."
                models = [str(m.get("name", "")) for m in resp.json().get("models", [])]
                if not any(m == self.model or m.startswith(f"{self.model}:") for m in models):
                    return False, f"Model '{self.model}' is not pulled in Ollama."
                return True, None
        except httpx.RequestError:
            return False, "Cannot reach Ollama service at configured OLLAMA_BASE_URL."

    def _post_chat(self, payload: dict) -> dict:
        body = {"think": False, **payload}
        try:
            with httpx.Client(timeout=float(self.timeout_seconds)) as client:
                resp = client.post(f"{self._base_url}/api/chat", json=body)
                if resp.status_code == 400 and "think" in resp.text.lower():
                    body.pop("think", None)
                    resp = client.post(f"{self._base_url}/api/chat", json=body)
        except httpx.TimeoutException as exc:
            raise LLMProviderError(
                status_code=504,
                code="LLM_TIMEOUT",
                message="Ollama request timed out.",
                provider=self.provider_name,
                retryable=True,
            ) from exc
        except httpx.RequestError as exc:
            raise LLMProviderError(
                status_code=503,
                code="LLM_PROVIDER_UNAVAILABLE",
                message="Unable to connect to Ollama service.",
                provider=self.provider_name,
                retryable=True,
            ) from exc

        if resp.status_code == 404:
            raise LLMProviderError(
                status_code=400,
                code="LLM_UNSUPPORTED_MODEL",
                message=f"Ollama model '{self.model}' was not found.",
                provider=self.provider_name,
                retryable=False,
            )
        if resp.status_code == 429:
            raise LLMProviderError(
                status_code=429,
                code="LLM_RATE_LIMITED",
                message="Ollama rate limit reached.",
                provider=self.provider_name,
                retryable=True,
            )
        if resp.status_code >= 500:
            raise LLMProviderError(
                status_code=503,
                code="LLM_PROVIDER_UNAVAILABLE",
                message="Ollama service returned an upstream error.",
                provider=self.provider_name,
                retryable=True,
            )
        if resp.status_code == 400:
            err_msg = ""
            try:
                err_msg = str(resp.json().get("error", ""))[:200]
            except Exception:
                err_msg = ""
            lower_msg = err_msg.lower()
            if "context" in lower_msg or "length" in lower_msg or "token" in lower_msg:
                raise LLMProviderError(
                    status_code=400,
                    code="LLM_CONTEXT_EXCEEDED",
                    message="Analytical prompt exceeded Ollama's configured context window.",
                    provider=self.provider_name,
                    retryable=False,
                )
            raise LLMProviderError(
                status_code=502,
                code="LLM_INVALID_REQUEST",
                message=f"Ollama rejected request (400): {err_msg or 'invalid request payload'}.",
                provider=self.provider_name,
                retryable=False,
            )
        if resp.status_code != 200:
            raise LLMProviderError(
                status_code=502,
                code="LLM_PROVIDER_UNAVAILABLE",
                message=f"Ollama rejected request with status {resp.status_code}.",
                provider=self.provider_name,
                retryable=False,
            )
        return resp.json()

    def _generate_text_once(self, *, system_prompt: str, user_prompt: str) -> LLMResponse[BaseModel]:
        data = self._post_chat(
            {
                "model": self.model,
                "stream": False,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "options": {
                    "temperature": 0.1,
                    "num_predict": self.max_output_tokens,
                    "num_ctx": 8192,
                },
            }
        )
        text = str(data.get("message", {}).get("content", ""))
        prompt_toks = int(data.get("prompt_eval_count") or 0)
        comp_toks = int(data.get("eval_count") or 0)
        return LLMResponse(
            text=text,
            usage=TokenUsage(
                prompt_tokens=prompt_toks,
                completion_tokens=comp_toks,
                total_tokens=prompt_toks + comp_toks,
            ),
        )

    def _generate_structured_once(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema: type[T],
    ) -> LLMResponse[T]:
        data = self._post_chat(
            {
                "model": self.model,
                "stream": False,
                "format": schema.model_json_schema(),
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "options": {
                    "temperature": 0.1,
                    "num_predict": self.max_output_tokens,
                    "num_ctx": 8192,
                },
            }
        )
        text = str(data.get("message", {}).get("content", ""))
        parsed = validate_structured_json(text, schema, self.provider_name)
        prompt_toks = int(data.get("prompt_eval_count") or 0)
        comp_toks = int(data.get("eval_count") or 0)
        return LLMResponse(
            text=text,
            parsed=parsed,
            usage=TokenUsage(
                prompt_tokens=prompt_toks,
                completion_tokens=comp_toks,
                total_tokens=prompt_toks + comp_toks,
            ),
        )
