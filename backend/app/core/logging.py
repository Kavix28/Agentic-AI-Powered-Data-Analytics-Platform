"""Structured JSON logging with request context and secret redaction."""

from __future__ import annotations

import json
import logging
import re
from contextvars import ContextVar
from typing import Any

from app.core.ids import utc_now_iso

request_id_ctx: ContextVar[str | None] = ContextVar("request_id", default=None)

_REDACTION_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"Bearer\s+[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE), "Bearer [REDACTED]"),
    (re.compile(r"AIza[0-9A-Za-z\-_]{20,}"), "[REDACTED_GEMINI_KEY]"),
    (re.compile(r"sk-[A-Za-z0-9\-_]{16,}"), "[REDACTED_API_KEY]"),
    (re.compile(r"\bsess_[0-9a-fA-F]{8,}\b"), "sess_[REDACTED]"),
    (re.compile(r"\bsec_[0-9a-fA-F]{12,}\b"), "sec_[REDACTED]"),
    (
        re.compile(r"((?:api_key|apikey|token|secret|password)\s*[=:]\s*)([^\s,;\"']+)", re.IGNORECASE),
        r"\1[REDACTED]",
    ),
)

_SENSITIVE_KEYS = frozenset(
    {
        "api_key",
        "apikey",
        "authorization",
        "token",
        "access_token",
        "session_token",
        "x-session-id",
        "x-session-token",
        "secret",
        "password",
    }
)


def redact_text(value: str) -> str:
    """Mask known credential patterns in free-form log strings."""
    masked = value
    for pattern, replacement in _REDACTION_PATTERNS:
        masked = pattern.sub(replacement, masked)
    return masked


def _sanitize_extra_value(key: str, value: Any) -> Any:
    if key.lower() in _SENSITIVE_KEYS:
        return "[REDACTED]"
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        return {k: _sanitize_extra_value(str(k), v) for k, v in value.items()}
    return value


class JsonFormatter(logging.Formatter):
    """Render log records as single-line JSON objects with UTC timestamps."""

    _RESERVED_RECORD_ATTRS = frozenset(logging.LogRecord("", 0, "", 0, "", (), None).__dict__.keys()) | {
        "message",
        "asctime",
    }

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": utc_now_iso(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_text(record.getMessage()),
        }
        req_id = request_id_ctx.get()
        if req_id:
            payload["request_id"] = req_id

        for key, value in record.__dict__.items():
            if key not in self._RESERVED_RECORD_ATTRS and not key.startswith("_"):
                payload[key] = _sanitize_extra_value(key, value)

        if record.exc_info and record.exc_info[0] is not None:
            payload["exception_type"] = record.exc_info[0].__name__
            payload["exception_message"] = redact_text(str(record.exc_info[1] or ""))

        return json.dumps(payload, default=str, ensure_ascii=True)


def configure_logging(level: str = "INFO") -> None:
    """Configure root logger for structured JSON output."""
    root = logging.getLogger()
    root.setLevel(level)
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root.handlers.clear()
    root.addHandler(handler)
    # Disable uvicorn.access default handler so unredacted session paths/tokens are never logged;
    # request_context_middleware emits redacted structured JSON access logs instead.
    uvicorn_access = logging.getLogger("uvicorn.access")
    uvicorn_access.handlers.clear()
    uvicorn_access.propagate = False
    uvicorn_access.disabled = True
