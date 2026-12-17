"""UTC timestamp and cryptographically secure identifier helpers."""

from __future__ import annotations

import hashlib
import re
import secrets
import uuid
from datetime import UTC, datetime, timedelta

_SESSION_ID_RE = re.compile(r"^sess_[0-9a-f]{32}$")
_SESSION_TOKEN_RE = re.compile(r"^sec_[0-9a-f]{48}$")


def utc_now() -> datetime:
    """Return the current timezone-aware UTC datetime."""
    return datetime.now(UTC)


def utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp string ending in Z."""
    return utc_now().isoformat().replace("+00:00", "Z")


def utc_after_hours_iso(hours: int) -> str:
    """Return an ISO-8601 UTC timestamp string `hours` ahead of now."""
    return (utc_now() + timedelta(hours=hours)).isoformat().replace("+00:00", "Z")


def utc_after_seconds_iso(seconds: int) -> str:
    """Return an ISO-8601 UTC timestamp string `seconds` ahead of now."""
    return (utc_now() + timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z")


def generate_id(prefix: str, hex_length: int = 16) -> str:
    """Generate a prefixed UUID4 identifier."""
    return f"{prefix}_{uuid.uuid4().hex[:hex_length]}"


def generate_session_id() -> str:
    """Generate a cryptographically random 128-bit session identifier."""
    return f"sess_{secrets.token_hex(16)}"


def generate_session_token() -> str:
    """Generate a high-entropy secret session authorization token."""
    return f"sec_{secrets.token_hex(24)}"


def hash_token(token: str) -> str:
    """Return deterministic SHA-256 hex digest of a session authorization token."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def is_valid_session_id(session_id: str) -> bool:
    """Return True if session_id matches the strict sess_<32-hex> format."""
    return bool(_SESSION_ID_RE.match(session_id))


def is_valid_session_token(token: str) -> bool:
    """Return True if token matches the strict sec_<48-hex> format."""
    return bool(_SESSION_TOKEN_RE.match(token))
