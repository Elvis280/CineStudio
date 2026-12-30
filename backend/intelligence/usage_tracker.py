"""Per-request token accounting, budget reservation, and secret redaction."""

from __future__ import annotations

import re
import json
import os
from pathlib import Path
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
    """Aggregated token usage, cache stats, and remaining budgets for a generation run."""

    total_requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0
    total_tokens: int = 0
    estimated_tokens_only: int = 0
    cache_hits: int = 0
    cache_misses: int = 0
    retry_count: int = 0
    fallback_count: int = 0
    remaining_requests: int | None = None
    remaining_tokens: int | None = None
    by_provider: dict[str, ProviderUsageSubtotal] = Field(default_factory=dict)


class UsageTracker:
    """In-memory ledger tracking reservations, reported usage, cache stats, and budgets."""

    def __init__(
        self,
        *,
        generation_id: str,
        max_total_tokens: int = 40_000,
        max_requests: int | None = None,
        state_path: Path | None = None,
    ) -> None:
        self._generation_id = generation_id
        self._max_total_tokens = max_total_tokens
        self._max_requests = max_requests
        self._base_requests = max_requests
        self._base_total_tokens = max_total_tokens
        self._reserved_total = 0
        self._reserved_requests = 0
        self._reserved_by_provider: dict[str, int] = {}
        self._cache_hits = 0
        self._cache_misses = 0
        self._fallback_count = 0
        self._records: list[LLMUsageRecord] = []
        self._state_path = state_path
        if state_path is not None and state_path.is_file():
            saved=json.loads(state_path.read_text(encoding="utf-8"))
            if saved.get("generation_id")!=generation_id:
                raise ValueError("Usage ledger belongs to another job.")
            self._reserved_total=int(saved["reserved_total"])
            self._reserved_requests=int(saved["reserved_requests"])
            self._reserved_by_provider=dict(saved.get("reserved_by_provider",{}))
            self._cache_hits=int(saved.get("cache_hits",0))
            self._cache_misses=int(saved.get("cache_misses",0))
            self._fallback_count=int(saved.get("fallback_count",0))
            self._records=[LLMUsageRecord.model_validate(r) for r in saved.get("records",[])]

    def _persist(self) -> None:
        if self._state_path is None:
            return
        state={"generation_id":self._generation_id,"reserved_total":self._reserved_total,
               "reserved_requests":self._reserved_requests,"reserved_by_provider":self._reserved_by_provider,
               "cache_hits":self._cache_hits,
               "cache_misses":self._cache_misses,"fallback_count":self._fallback_count,
               "records":[r.model_dump(mode="json") for r in self._records]}
        self._state_path.parent.mkdir(parents=True,exist_ok=True)
        tmp=self._state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state),encoding="utf-8")
        os.replace(tmp,self._state_path)

    @property
    def records(self) -> list[LLMUsageRecord]:
        return list(self._records)

    def record_cache_hit(self) -> None:
        self._cache_hits += 1
        self._persist()

    def record_cache_miss(self) -> None:
        self._cache_misses += 1
        self._persist()

    def record_fallback(self) -> None:
        self._fallback_count += 1
        self._persist()

    def enable_localization_budget(self, *, additional_requests: int, additional_tokens: int) -> None:
        """Idempotent extension for the post-storyboard language stage only.

        Previously reserved requests/tokens remain in the persistent ledger; provider
        rate limits and the free-only model allowlist are still checked by the router.
        """
        if additional_requests < 0 or additional_tokens < 0:
            raise ValueError("Localization budget must be nonnegative.")
        self._max_requests = None if self._base_requests is None else self._base_requests + additional_requests
        self._max_total_tokens = self._base_total_tokens + additional_tokens

    def can_reserve(self, provider: str, estimated_tokens: int) -> tuple[bool, str | None]:
        if self._max_requests is not None and self._reserved_requests + 1 > self._max_requests:
            return (
                False,
                f"Per-video LLM request budget exceeded ({self._reserved_requests}+1 > {self._max_requests}).",
            )
        if self._reserved_total + estimated_tokens > self._max_total_tokens:
            return (
                False,
                f"Global token budget exceeded ({self._reserved_total}+{estimated_tokens} > {self._max_total_tokens}).",
            )
        return True, None

    def reserve(self, provider: str, estimated_tokens: int) -> None:
        self._reserved_requests += 1
        self._reserved_total += max(0, estimated_tokens)
        self._reserved_by_provider[provider] = (
            self._reserved_by_provider.get(provider, 0) + max(0, estimated_tokens)
        )
        self._persist()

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
            input_tok = estimated_tokens  # Unknown failed-request usage is conservatively reserved.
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
        self._persist()
        return record

    def summarize(self) -> TokenUsageSummary:
        summary = TokenUsageSummary(
            cache_hits=self._cache_hits,
            cache_misses=self._cache_misses,
            fallback_count=self._fallback_count,
        )
        for r in self._records:
            summary.total_requests += 1
            summary.input_tokens += r.input_tokens
            summary.output_tokens += r.output_tokens
            summary.reasoning_tokens += r.reasoning_tokens or 0
            summary.total_tokens += r.total_tokens
            summary.retry_count += r.retry_count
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
        summary.total_requests=max(summary.total_requests,self._reserved_requests)
        summary.estimated_tokens_only += max(0,self._reserved_total-summary.total_tokens)
        summary.total_tokens=max(summary.total_tokens,self._reserved_total)
        summary.remaining_requests = None if self._max_requests is None else max(0, self._max_requests - self._reserved_requests)
        summary.remaining_tokens = max(0, self._max_total_tokens - self._reserved_total)
        return summary
