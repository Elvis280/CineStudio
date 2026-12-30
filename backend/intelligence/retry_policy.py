"""Error classification, Retry-After parsing, and exponential backoff with jitter."""

from __future__ import annotations

import random
from enum import Enum


class ErrorCategory(str, Enum):
    """Structured error taxonomy for routing, retries, and usage accounting."""

    RATE_LIMIT = "rate_limit"
    TIMEOUT = "timeout"
    TRANSIENT = "transient"
    AUTH = "auth"
    BAD_REQUEST = "bad_request"
    UNSUPPORTED_PARAMETER = "unsupported_parameter"
    VALIDATION = "validation"
    BUDGET_EXHAUSTED = "budget_exhausted"
    CONFIG = "config"
    UNKNOWN = "unknown"


RETRYABLE_CATEGORIES = frozenset(
    {
        ErrorCategory.RATE_LIMIT,
        ErrorCategory.TIMEOUT,
        ErrorCategory.TRANSIENT,
    }
)

FALLBACK_ELIGIBLE_CATEGORIES = frozenset(
    {
        ErrorCategory.RATE_LIMIT,
        ErrorCategory.TIMEOUT,
        ErrorCategory.TRANSIENT,
        ErrorCategory.AUTH,
        ErrorCategory.UNSUPPORTED_PARAMETER,
        ErrorCategory.VALIDATION,
        ErrorCategory.BUDGET_EXHAUSTED,
        ErrorCategory.CONFIG,
    }
)


def classify_http_error(status_code: int, body_text: str = "") -> ErrorCategory:
    lower = body_text.lower()
    if status_code == 429 or (status_code == 413 and any(h in lower for h in ('rate_limit','tokens per minute','tpm'))):
        return ErrorCategory.RATE_LIMIT
    if status_code in {401, 403}:
        return ErrorCategory.AUTH
    if status_code == 400:
        # Groq reports invalid generated JSON as HTTP 400, not a client input error.
        if "json_validate_failed" in lower or "failed to validate json" in lower:
            return ErrorCategory.VALIDATION
        if any(hint in lower for hint in ("unsupported", "unknown parameter", "not supported", "unrecognized")):
            return ErrorCategory.UNSUPPORTED_PARAMETER
        return ErrorCategory.BAD_REQUEST
    if status_code in {408, 504}:
        return ErrorCategory.TIMEOUT
    if status_code in {500, 502, 503, 529}:
        return ErrorCategory.TRANSIENT
    return ErrorCategory.UNKNOWN


def parse_retry_after_seconds(header_value: str | None, *, cap_seconds: float = 30.0) -> float | None:
    if not header_value:
        return None
    try:
        seconds = float(header_value.strip())
    except ValueError:
        return None
    if seconds <= 0:
        return None
    return min(seconds, cap_seconds)


def compute_backoff_seconds(
    attempt: int,
    *,
    base_seconds: float = 0.5,
    cap_seconds: float = 15.0,
    retry_after_seconds: float | None = None,
) -> float:
    """Compute bounded exponential backoff with small random jitter."""
    if retry_after_seconds is not None:
        return min(retry_after_seconds, cap_seconds)
    raw = min(cap_seconds, base_seconds * (2**attempt))
    jitter = random.uniform(0.0, min(0.25, raw * 0.2))
    return raw + jitter
