"""Per-request token accounting, budget reservation, and secret redaction."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, Field

_SECRET_PATTERNS = (
    re.compile(r"(Bearer\s+)[A-Za-z0-9._\-+/=]{8,}", re.IGNORECASE),
    re.compile(r"(sk-[A-Za-z0-9_\-]{12,})"),
    re.compile(r"(gsk_[A-Za-z0-9_\-]{12,})"),
    re.compile(r"(AIza[0-9A-Za-z_\-]{20,})"),
    re.compile(r"(gh[pousr]_[A-Za-z0-9]{20,})"),
)


def redact_secrets(text: str | None) -> str | None:
    """Redact common API key/token patterns before logging or persisting error strings."""
    if not text:
        return text
    cleaned = text
    for pattern in _SECRET_PATTERNS:
        if pattern.groups == 1 and "Bearer" in pattern.pattern:
            cleaned = pattern.sub(r"\1[REDACTED]", cleaned)
        else:
            cleaned = pattern.sub("[REDACTED]", cleaned)
    return cleaned


def estimate_tokens(text: str) -> int:
    """Conservative heuristic (~4 chars per token) used only for pre-request reservation."""
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


class LLMUsageRecord(BaseModel):
    """Persisted accounting entry for a single outbound LLM request attempt."""

    generation_id: str
    chapter_id: str | None = None
    task_type: str
    provider: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int | None = None
    total_tokens: int = 0
    usage_source: str = "reported"  # reported | estimated
    latency_ms: float = 0.0
    retry_count: int = 0
    status: str = "success"  # success | error | fallback | budget_blocked
    error_category: str | None = None
    error_message: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ProviderUsageSubtotal(BaseModel):
    """Aggregated token usage for a single provider."""

    provider: str
    requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0
    total_tokens: int = 0
    estimated_requests: int = 0


class TokenUsageSummary(BaseModel):
    """Aggregated token usage across all providers for a generation run."""

    total_requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0
    total_tokens: int = 0
    estimated_tokens_only: int = 0
    by_provider: dict[str, ProviderUsageSubtotal] = Field(default_factory=dict)


class UsageTracker:
    """In-memory ledger tracking reservations, reported usage, and generation budgets."""

    def __init__(
        self,
        *,
        generation_id: str,
        max_total_tokens: int,
        provider_budgets: dict[str, int] | None = None,
    ) -> None:
        self._generation_id = generation_id
        self._max_total_tokens = max_total_tokens
        self._provider_budgets = dict(provider_budgets or {})
        self._reserved_total = 0
        self._reserved_by_provider: dict[str, int] = {}
        self._records: list[LLMUsageRecord] = []

    @property
    def records(self) -> list[LLMUsageRecord]:
        return list(self._records)

    def can_reserve(self, provider: str, estimated_tokens: int) -> tuple[bool, str | None]:
        if self._reserved_total + estimated_tokens > self._max_total_tokens:
            return (
                False,
                f"Global token budget exceeded ({self._reserved_total}+{estimated_tokens} > {self._max_total_tokens}).",
            )
        prov_limit = self._provider_budgets.get(provider)
        if prov_limit is not None:
            prov_used = self._reserved_by_provider.get(provider, 0)
            if prov_used + estimated_tokens > prov_limit:
                return (
                    False,
                    f"Provider '{provider}' token budget exceeded ({prov_used}+{estimated_tokens} > {prov_limit}).",
                )
        return True, None

    def reserve(self, provider: str, estimated_tokens: int) -> None:
        self._reserved_total += max(0, estimated_tokens)
        self._reserved_by_provider[provider] = (
            self._reserved_by_provider.get(provider, 0) + max(0, estimated_tokens)
        )

    def reconcile_and_record(
        self,
        *,
        provider: str,
        model: str,
        task_type: str,
        chapter_id: str | None,
        estimated_tokens: int,
        raw_usage: dict[str, Any] | None,
        reasoning_included_in_total: bool,
        latency_ms: float,
        retry_count: int,
        status: str,
        error_category: str | None = None,
        error_message: str | None = None,
    ) -> LLMUsageRecord:
        if raw_usage and isinstance(raw_usage, dict):
            input_tok = int(raw_usage.get("prompt_tokens") or raw_usage.get("input_tokens") or 0)
            output_tok = int(raw_usage.get("completion_tokens") or raw_usage.get("output_tokens") or 0)
            reasoning_tok: int | None = None
            details = raw_usage.get("completion_tokens_details")
            if isinstance(details, dict) and details.get("reasoning_tokens") is not None:
                reasoning_tok = int(details["reasoning_tokens"])
            elif raw_usage.get("reasoning_tokens") is not None:
                reasoning_tok = int(raw_usage["reasoning_tokens"])

            reported_total = raw_usage.get("total_tokens")
            if reported_total is not None:
                total_tok = int(reported_total)
            elif reasoning_tok and not reasoning_included_in_total:
                total_tok = input_tok + output_tok + reasoning_tok
            else:
                total_tok = input_tok + output_tok
            usage_source = "reported"
        else:
            input_tok = estimated_tokens if status == "success" else 0
            output_tok = 0
            reasoning_tok = None
            total_tok = input_tok
            usage_source = "estimated"

        # Reconcile reservation with actual total
        delta = total_tok - estimated_tokens
        self._reserved_total = max(0, self._reserved_total + delta)
        self._reserved_by_provider[provider] = max(
            0, self._reserved_by_provider.get(provider, 0) + delta
        )

        record = LLMUsageRecord(
            generation_id=self._generation_id,
            chapter_id=chapter_id,
            task_type=task_type,
            provider=provider,
            model=model,
            input_tokens=input_tok,
            output_tokens=output_tok,
            reasoning_tokens=reasoning_tok,
            total_tokens=total_tok,
            usage_source=usage_source,
            latency_ms=round(latency_ms, 2),
            retry_count=retry_count,
            status=status,
            error_category=error_category,
            error_message=redact_secrets(error_message),
        )
        self._records.append(record)
        return record

    def summarize(self) -> TokenUsageSummary:
        summary = TokenUsageSummary()
        for r in self._records:
            summary.total_requests += 1
            summary.input_tokens += r.input_tokens
            summary.output_tokens += r.output_tokens
            summary.reasoning_tokens += r.reasoning_tokens or 0
            summary.total_tokens += r.total_tokens
            if r.usage_source == "estimated":
                summary.estimated_tokens_only += r.total_tokens
            sub = summary.by_provider.get(r.provider)
            if sub is None:
                sub = ProviderUsageSubtotal(provider=r.provider)
                summary.by_provider[r.provider] = sub
            sub.requests += 1
            sub.input_tokens += r.input_tokens
            sub.output_tokens += r.output_tokens
            sub.reasoning_tokens += r.reasoning_tokens or 0
            sub.total_tokens += r.total_tokens
            if r.usage_source == "estimated":
                sub.estimated_requests += 1
        return summary
