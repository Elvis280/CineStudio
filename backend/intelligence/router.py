"""Task-based multi-provider LLM router with rate limits, budgets, and fallback."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import TypeVar

from pydantic import BaseModel

from backend.intelligence.provider import LLMGenerationResult, LLMProviderError
from backend.intelligence.provider_registry import ProviderRegistry
from backend.intelligence.rate_limiter import ProviderRateLimiter
from backend.intelligence.retry_policy import (
    FALLBACK_ELIGIBLE_CATEGORIES,
    ErrorCategory,
)
from backend.intelligence.usage_tracker import UsageTracker, estimate_tokens, redact_secrets

T = TypeVar("T", bound=BaseModel)


@dataclass
class FallbackEvent:
    """Audit record emitted whenever routing skips or falls back from a provider."""

    task_type: str
    chapter_id: str | None
    from_provider: str
    to_provider: str | None
    reason: str
    error_category: str


@dataclass
class RoutedCallResult:
    """Result returned by LLMRouter with full provenance and fallback info."""

    result: LLMGenerationResult
    fallback_events: list[FallbackEvent] = field(default_factory=list)


class LLMRouter:
    """Routes structured generation tasks across registered providers with fallback."""

    def __init__(
        self,
        registry: ProviderRegistry,
        *,
        rate_limiter: ProviderRateLimiter | None = None,
    ) -> None:
        self._registry = registry
        self._rate_limiter = rate_limiter or ProviderRateLimiter()
        for name, pcfg in registry.config.providers.items():
            self._rate_limiter.configure_provider(
                name,
                max_rpm=pcfg.max_requests_per_minute,
                max_tpm=pcfg.max_tokens_per_minute,
            )

    @property
    def registry(self) -> ProviderRegistry:
        return self._registry

    async def route_structured(
        self,
        *,
        task_type: str,
        chapter_id: str | None,
        system_prompt: str,
        user_payload: dict,
        response_model: type[T],
        usage_tracker: UsageTracker,
    ) -> RoutedCallResult:
        rule = self._registry.config.routing.get(task_type)
        if rule is None:
            raise LLMProviderError(
                f"No routing rule configured for task '{task_type}'.",
                category=ErrorCategory.CONFIG,
            )

        candidates = rule.candidate_chain()
        est_input = estimate_tokens(system_prompt) + estimate_tokens(json.dumps(user_payload))
        fallback_events: list[FallbackEvent] = []
        errors: list[str] = []

        for idx, prov_name in enumerate(candidates):
            next_provider = candidates[idx + 1] if idx + 1 < len(candidates) else None
            entry = self._registry.get(prov_name)
            if entry is None or not entry.available or entry.provider is None:
                reason = entry.reason if entry else f"Provider '{prov_name}' is not registered."
                fallback_events.append(
                    FallbackEvent(
                        task_type=task_type,
                        chapter_id=chapter_id,
                        from_provider=prov_name,
                        to_provider=next_provider,
                        reason=reason or "unavailable",
                        error_category=ErrorCategory.CONFIG.value,
                    )
                )
                errors.append(f"{prov_name}: {reason}")
                continue

            # Pre-request budget reservation
            can_budget, budget_reason = usage_tracker.can_reserve(prov_name, est_input)
            if not can_budget:
                fallback_events.append(
                    FallbackEvent(
                        task_type=task_type,
                        chapter_id=chapter_id,
                        from_provider=prov_name,
                        to_provider=next_provider,
                        reason=budget_reason or "budget_exhausted",
                        error_category=ErrorCategory.BUDGET_EXHAUSTED.value,
                    )
                )
                errors.append(f"{prov_name}: {budget_reason}")
                continue

            # Pre-request rate-limit check
            can_rate, rate_reason = self._rate_limiter.try_reserve(prov_name, est_input)
            if not can_rate:
                fallback_events.append(
                    FallbackEvent(
                        task_type=task_type,
                        chapter_id=chapter_id,
                        from_provider=prov_name,
                        to_provider=next_provider,
                        reason=rate_reason or "rate_limit",
                        error_category=ErrorCategory.RATE_LIMIT.value,
                    )
                )
                errors.append(f"{prov_name}: {rate_reason}")
                continue

            usage_tracker.reserve(prov_name, est_input)
            provider = entry.provider

            try:
                res = await provider.generate_structured_with_meta(
                    task_name=task_type,
                    system_prompt=system_prompt,
                    user_payload=user_payload,
                    response_model=response_model,
                    max_retries=entry.config.max_retries,
                )
                res.provider_name = prov_name
                rec = usage_tracker.reconcile_and_record(
                    provider=prov_name,
                    model=res.model_name,
                    task_type=task_type,
                    chapter_id=chapter_id,
                    estimated_tokens=est_input,
                    raw_usage=res.raw_usage,
                    reasoning_included_in_total=res.reasoning_included_in_total,
                    latency_ms=res.latency_ms,
                    retry_count=res.retry_count,
                    status="success",
                )
                self._rate_limiter.reconcile(
                    prov_name,
                    estimated_tokens=est_input,
                    actual_tokens=rec.total_tokens,
                )
                return RoutedCallResult(result=res, fallback_events=fallback_events)

            except LLMProviderError as exc:
                if exc.category == ErrorCategory.RATE_LIMIT:
                    self._rate_limiter.set_cooldown(
                        prov_name,
                        exc.retry_after_seconds if exc.retry_after_seconds else 15.0,
                    )
                usage_tracker.reconcile_and_record(
                    provider=prov_name,
                    model=provider.model_name,
                    task_type=task_type,
                    chapter_id=chapter_id,
                    estimated_tokens=est_input,
                    raw_usage=None,
                    reasoning_included_in_total=entry.config.capabilities.reasoning_included_in_total,
                    latency_ms=0.0,
                    retry_count=entry.config.max_retries,
                    status="fallback" if next_provider else "error",
                    error_category=exc.category.value,
                    error_message=str(exc),
                )
                safe_msg = redact_secrets(str(exc)) or exc.category.value
                errors.append(f"{prov_name}: {safe_msg}")
                fallback_events.append(
                    FallbackEvent(
                        task_type=task_type,
                        chapter_id=chapter_id,
                        from_provider=prov_name,
                        to_provider=next_provider,
                        reason=safe_msg,
                        error_category=exc.category.value,
                    )
                )
                if exc.category not in FALLBACK_ELIGIBLE_CATEGORIES:
                    raise

        raise LLMProviderError(
            f"All configured providers failed for task '{task_type}': {'; '.join(errors)}",
            category=ErrorCategory.RATE_LIMIT
            if any("rate_limit" in e.error_category for e in fallback_events)
            else ErrorCategory.TRANSIENT,
        )
