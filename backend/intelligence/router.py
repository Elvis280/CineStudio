"""Task-based multi-provider free-tier LLM router with quota, cache, allowlist, and fallback."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, TypeVar

from pydantic import BaseModel

from backend.intelligence.provider import LLMGenerationResult, LLMProviderError
from backend.intelligence.provider_registry import ProviderRegistry
from backend.intelligence.providers.openai_compatible import OpenAICompatibleProvider
from backend.intelligence.rate_limiter import ProviderRateLimiter
from backend.intelligence.response_cache import LLMResponseCache, build_cache_key
from backend.intelligence.retry_policy import (
    FALLBACK_ELIGIBLE_CATEGORIES,
    ErrorCategory,
)
from backend.intelligence.usage_tracker import UsageTracker, estimate_tokens, redact_secrets
from backend.storage.database import RepositoryDatabase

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
    """Result returned by LLMRouter with full provenance, cache status, and fallback info."""

    result: LLMGenerationResult
    fallback_events: list[FallbackEvent] = field(default_factory=list)
    cache_hit: bool = False


class LLMRouter:
    """Routes structured tasks across allowlisted free-tier providers with caching & quotas."""

    def __init__(
        self,
        registry: ProviderRegistry,
        *,
        rate_limiter: ProviderRateLimiter | None = None,
        database: RepositoryDatabase | None = None,
        response_cache: LLMResponseCache | None = None,
    ) -> None:
        self._registry = registry
        self._rate_limiter = rate_limiter or ProviderRateLimiter(database=database)
        if database is not None and rate_limiter is None:
            self._rate_limiter.attach_database(database)
        self._response_cache = response_cache or (LLMResponseCache(database) if database is not None else None)
        for name, pcfg in registry.config.providers.items():
            self._rate_limiter.configure_provider(
                name,
                max_rpm=pcfg.max_requests_per_minute,
                max_tpm=pcfg.max_tokens_per_minute,
                max_rpd=pcfg.max_requests_per_day,
                max_tpd=pcfg.max_tokens_per_day,
            )

    @property
    def registry(self) -> ProviderRegistry:
        return self._registry

    @property
    def rate_limiter(self) -> ProviderRateLimiter:
        return self._rate_limiter

    def quota_snapshot(self) -> dict[str, dict[str, Any]]:
        """Return safe remaining quota telemetry across all configured providers."""
        return {
            name: self._rate_limiter.quota_snapshot(name, model=entry.provider.model_name if entry.provider else entry.config.model)
            for name, entry in self._registry._entries.items()
        }

    async def route_structured(
        self,
        *,
        task_type: str,
        chapter_id: str | None,
        system_prompt: str,
        user_payload: dict,
        response_model: type[T],
        usage_tracker: UsageTracker,
        repository_id: str = "",
        commit_sha: str = "",
        prompt_version: str = "3.1.0",
        generation_params: dict[str, Any] | None = None,
        use_cache: bool = True,
    ) -> RoutedCallResult:
        rule = self._registry.config.routing.get(task_type)
        if rule is None:
            raise LLMProviderError(
                f"No routing rule configured for task '{task_type}'.",
                category=ErrorCategory.CONFIG,
            )

        candidates = rule.candidate_chain()
        est_input = estimate_tokens(system_prompt) + estimate_tokens(json.dumps(user_payload, default=str))
        fallback_events: list[FallbackEvent] = []
        errors: list[str] = []
        saw_budget_block = False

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

            model_name = entry.provider.model_name

            # 1. Strict free-only allowlist gate (NEVER silently switch to paid/non-allowlisted models)
            allowed, allow_reason = self._registry.config.is_model_allowed_free(prov_name, model_name)
            if not allowed:
                fallback_events.append(
                    FallbackEvent(
                        task_type=task_type,
                        chapter_id=chapter_id,
                        from_provider=prov_name,
                        to_provider=next_provider,
                        reason=allow_reason or "blocked_by_free_only_mode",
                        error_category=ErrorCategory.CONFIG.value,
                    )
                )
                errors.append(f"{prov_name}: {allow_reason}")
                continue

            # 2. Persistent validated response cache lookup (BEFORE reserving quota or calling API!)
            cache_meta: tuple[str, str, str] | None = None
            if use_cache and self._response_cache is not None and repository_id and commit_sha:
                cache_meta = build_cache_key(
                    repository_id=repository_id,
                    commit_sha=commit_sha,
                    provider=prov_name,
                    model=model_name,
                    task_type=task_type,
                    prompt_version=prompt_version,
                    system_prompt=system_prompt,
                    user_payload=user_payload,
                    response_model=response_model,
                    generation_params=generation_params,
                )
                cached = self._response_cache.get(cache_key=cache_meta[0], response_model=response_model)
                if cached is not None:
                    usage_tracker.record_cache_hit()
                    return RoutedCallResult(
                        result=LLMGenerationResult(
                            data=cached,
                            provider_name=prov_name,
                            model_name=model_name,
                            is_mock=False,
                            raw_usage={"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                            latency_ms=0.0,
                            retry_count=0,
                        ),
                        fallback_events=fallback_events,
                        cache_hit=True,
                    )
                usage_tracker.record_cache_miss()

            # Include actual schema and bounded completion allowance for free-only HTTP calls.
            provider = entry.provider
            guarded = self._registry.config.free_only_mode and isinstance(provider, OpenAICompatibleProvider)
            estimate=est_input
            output_cap=None
            if guarded:
                estimate += estimate_tokens(json.dumps(response_model.model_json_schema())) + 64
                remaining=usage_tracker.summarize().remaining_tokens or 0
                output_cap=min(2048,max(128,remaining-estimate))
                estimate += output_cap
            # 3. Pre-request per-video budget reservation (requests + tokens)
            can_budget, budget_reason = usage_tracker.can_reserve(prov_name, estimate)
            if not can_budget:
                saw_budget_block = True
                fallback_events.append(
                    FallbackEvent(
                        task_type=task_type,
                        chapter_id=chapter_id,
                        from_provider=prov_name,
                        to_provider=None,
                        reason=budget_reason or "budget_exhausted",
                        error_category=ErrorCategory.BUDGET_EXHAUSTED.value,
                    )
                )
                errors.append(f"{prov_name}: {budget_reason}")
                break

            # 4. Concurrency-safe centralized quota check (RPM, RPD, TPM, TPD, headers, cooldowns)
            can_rate, rate_reason = await self._rate_limiter.try_reserve_async(
                prov_name, estimate, model=model_name
            )
            if not can_rate:
                usage_tracker.record_fallback()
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

            usage_tracker.reserve(prov_name, estimate)
            executed_retries=0
            async def reserve_retry():
                nonlocal executed_retries
                allowed,why=usage_tracker.can_reserve(prov_name,estimate)
                if not allowed:
                    raise LLMProviderError(why or "Per-video budget exceeded",category=ErrorCategory.BUDGET_EXHAUSTED)
                allowed,why=await self._rate_limiter.try_reserve_async(prov_name,estimate,model=model_name)
                if not allowed:
                    raise LLMProviderError(why or "Provider quota exhausted",category=ErrorCategory.RATE_LIMIT)
                usage_tracker.reserve(prov_name,estimate)
                executed_retries+=1
            extra = {"before_retry":reserve_retry,"max_output_tokens":output_cap} if guarded else {}
            try:
                res = await provider.generate_structured_with_meta(
                    task_name=task_type,
                    system_prompt=system_prompt,
                    user_payload=user_payload,
                    response_model=response_model,
                    max_retries=entry.config.max_retries,
                    **extra,
                )
                res.provider_name = prov_name
                if res.response_headers:
                    self._rate_limiter.ingest_rate_limit_headers(
                        prov_name, res.response_headers, model=res.model_name
                    )
                rec = usage_tracker.reconcile_and_record(
                    provider=prov_name,
                    model=res.model_name,
                    task_type=task_type,
                    chapter_id=chapter_id,
                    estimated_tokens=estimate,
                    raw_usage=res.raw_usage,
                    reasoning_included_in_total=res.reasoning_included_in_total,
                    latency_ms=res.latency_ms,
                    retry_count=res.retry_count,
                    status="success",
                )
                self._rate_limiter.reconcile(
                    prov_name,
                    estimated_tokens=estimate,
                    actual_tokens=rec.total_tokens,
                    model=res.model_name,
                )
                # Account for any extra retry attempts made inside the HTTP adapter
                if res.retry_count > 0 and not guarded and self._rate_limiter._db is not None:
                    from backend.intelligence.rate_limiter import _utc_day_key, _utc_minute_key
                    self._rate_limiter._db.increment_quota_usage(
                        provider=prov_name, model=res.model_name,
                        window_type="day", window_key=_utc_day_key(),
                        requests_delta=res.retry_count, tokens_delta=0,
                    )
                    self._rate_limiter._db.increment_quota_usage(
                        provider=prov_name, model=res.model_name,
                        window_type="minute", window_key=_utc_minute_key(),
                        requests_delta=res.retry_count, tokens_delta=0,
                    )
                # Cache ONLY successfully validated responses
                if cache_meta is not None and self._response_cache is not None:
                    self._response_cache.put(
                        cache_key=cache_meta[0],
                        repository_id=repository_id,
                        commit_sha=commit_sha,
                        provider=prov_name,
                        model=res.model_name,
                        task_type=task_type,
                        prompt_version=prompt_version,
                        input_hash=cache_meta[1],
                        schema_version=cache_meta[2],
                        validated_data=res.data,
                    )
                return RoutedCallResult(result=res, fallback_events=fallback_events, cache_hit=False)

            except LLMProviderError as exc:
                if exc.response_headers:
                    self._rate_limiter.ingest_rate_limit_headers(
                        prov_name, exc.response_headers, model=model_name
                    )
                if exc.category == ErrorCategory.RATE_LIMIT:
                    self._rate_limiter.set_cooldown(
                        prov_name,
                        exc.retry_after_seconds if exc.retry_after_seconds else 15.0,
                        model=model_name,
                    )
                usage_tracker.reconcile_and_record(
                    provider=prov_name,
                    model=provider.model_name,
                    task_type=task_type,
                    chapter_id=chapter_id,
                    estimated_tokens=estimate,
                    raw_usage=None,
                    reasoning_included_in_total=entry.config.capabilities.reasoning_included_in_total,
                    latency_ms=0.0,
                    retry_count=executed_retries if guarded else entry.config.max_retries,
                    status="fallback" if next_provider else "error",
                    error_category=exc.category.value,
                    error_message=str(exc),
                )
                if next_provider:
                    usage_tracker.record_fallback()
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

        categories = {event.error_category for event in fallback_events}
        # Preserve the practical cause when all available providers fail.
        if saw_budget_block or ErrorCategory.BUDGET_EXHAUSTED.value in categories:
            final_cat = ErrorCategory.BUDGET_EXHAUSTED
        elif ErrorCategory.RATE_LIMIT.value in categories:
            final_cat = ErrorCategory.RATE_LIMIT
        elif categories <= {ErrorCategory.CONFIG.value, ErrorCategory.AUTH.value}:
            final_cat = ErrorCategory.CONFIG
        elif ErrorCategory.VALIDATION.value in categories:
            final_cat = ErrorCategory.VALIDATION
        else:
            final_cat = ErrorCategory.TRANSIENT
        raise LLMProviderError(
            f"All configured providers failed for task '{task_type}': {'; '.join(errors)}",
            category=final_cat,
        )
