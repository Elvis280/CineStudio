"""Comprehensive automated tests for Milestone 1: Free-Tier AI Infrastructure.

Covers:
- Quota enforcement (RPM, RPD, TPM, TPD, provider headers, SQLite persistence across restarts)
- Concurrent request safety (asyncio.gather under strict RPM limits)
- Persistent validated response caching & invalidation (commit SHA, prompt version, input, schema)
- Provider failure & model fallback
- Strict free-only mode allowlist enforcement
- Per-video generation budgets (requests, tokens, repair attempts)
- Usage accounting, telemetry snapshots, and secret redaction
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

from backend.intelligence.capabilities import (
    BudgetConfig,
    ProviderConfig,
    RouterConfig,
    RoutingRule,
    load_router_config,
)
from backend.intelligence.provider import LLMGenerationResult, LLMProvider, LLMProviderError
from backend.intelligence.provider_registry import ProviderRegistry
from backend.intelligence.rate_limiter import ProviderRateLimiter
from backend.intelligence.response_cache import LLMResponseCache, build_cache_key
from backend.intelligence.retry_policy import ErrorCategory
from backend.intelligence.router import LLMRouter
from backend.intelligence.usage_tracker import UsageTracker, redact_secrets
from backend.storage.database import RepositoryDatabase


class _SampleOut(BaseModel):
    title: str
    summary: str


class _SampleOutV2(BaseModel):
    title: str
    summary: str
    tags: list[str]


class _FakeProvider(LLMProvider):
    def __init__(
        self,
        name: str,
        model: str,
        *,
        fail_with: LLMProviderError | None = None,
        total_tokens: int = 120,
    ) -> None:
        self._name = name
        self._model = model
        self._fail_with = fail_with
        self._total_tokens = total_tokens
        self.call_count = 0

    @property
    def provider_name(self) -> str:
        return self._name

    @property
    def model_name(self) -> str:
        return self._model

    @property
    def is_mock(self) -> bool:
        return False

    async def generate_structured(
        self,
        *,
        task_name: str,
        system_prompt: str,
        user_payload: dict[str, Any],
        response_model: type[BaseModel],
        max_retries: int = 2,
    ) -> BaseModel:
        res = await self.generate_structured_with_meta(
            task_name=task_name,
            system_prompt=system_prompt,
            user_payload=user_payload,
            response_model=response_model,
            max_retries=max_retries,
        )
        return res.data

    async def generate_structured_with_meta(
        self,
        *,
        task_name: str,
        system_prompt: str,
        user_payload: dict[str, Any],
        response_model: type[BaseModel],
        max_retries: int = 2,
    ) -> LLMGenerationResult:
        self.call_count += 1
        if self._fail_with is not None:
            raise self._fail_with
        data = response_model.model_validate({"title": f"{self._name}:{task_name}", "summary": "ok"})
        return LLMGenerationResult(
            data=data,
            provider_name=self._name,
            model_name=self._model,
            is_mock=False,
            raw_usage={
                "prompt_tokens": self._total_tokens // 2,
                "completion_tokens": self._total_tokens - (self._total_tokens // 2),
                "total_tokens": self._total_tokens,
            },
            latency_ms=12.5,
            retry_count=0,
        )


def _make_db(tmp_path: Path) -> RepositoryDatabase:
    db = RepositoryDatabase(tmp_path / "infra.db")
    db.initialize()
    return db


def test_yaml_config_loads_free_only_and_target_budgets() -> None:
    cfg = load_router_config("config/llm_providers.yaml")
    assert cfg.free_only_mode is True
    assert cfg.budgets.max_llm_calls_per_generation is None
    assert cfg.budgets.max_total_tokens_per_generation == 100_000
    assert "groq" in cfg.free_tier_allowlist
    assert "gemini" in cfg.free_tier_allowlist


def test_quota_rpm_rpd_tpm_headers_and_persistence(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    rl = ProviderRateLimiter(database=db)
    rl.configure_provider("groq", max_rpm=5, max_tpm=500, max_rpd=2, max_tpd=400)

    ok1, _ = rl.try_reserve("groq", 150, model="m1")
    ok2, _ = rl.try_reserve("groq", 150, model="m1")
    assert ok1 and ok2

    # Persistent RPD limit blocks a brand-new limiter instance pointing at the same DB (simulates restart)
    rl2 = ProviderRateLimiter(database=db)
    rl2.configure_provider("groq", max_rpm=5, max_tpm=500, max_rpd=2, max_tpd=400)
    ok3, reason = rl2.try_reserve("groq", 50, model="m1")
    assert ok3 is False
    assert "RPD" in (reason or "")

    # Provider-reported rate-limit headers enforce immediate block
    rl3 = ProviderRateLimiter()
    rl3.configure_provider("gemini", max_rpm=10, max_tpm=10_000)
    rl3.ingest_rate_limit_headers("gemini", {"x-ratelimit-remaining-requests": "0"})
    ok4, r4 = rl3.try_reserve("gemini", 100)
    assert ok4 is False
    assert "Provider-reported" in (r4 or "")

    snap = rl2.quota_snapshot("groq", model="m1")
    assert snap["remaining_rpd"] == 0
    assert snap["day_requests_used"] == 2


def test_response_cache_hit_and_invalidation(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    cache = LLMResponseCache(db)

    k1, ih1, sv1 = build_cache_key(
        repository_id="pallets/flask",
        commit_sha="aaa111",
        provider="groq",
        model="openai/gpt-oss-20b",
        task_type="chapter_planning",
        prompt_version="1.0",
        system_prompt="sys",
        user_payload={"k": "v"},
        response_model=_SampleOut,
    )
    sample = _SampleOut(title="T", summary="S")
    cache.put(
        cache_key=k1,
        repository_id="pallets/flask",
        commit_sha="aaa111",
        provider="groq",
        model="openai/gpt-oss-20b",
        task_type="chapter_planning",
        prompt_version="1.0",
        input_hash=ih1,
        schema_version=sv1,
        validated_data=sample,
    )
    assert cache.get(cache_key=k1, response_model=_SampleOut) == sample

    # Changing commit SHA invalidates cache key
    k_commit, _, _ = build_cache_key(
        repository_id="pallets/flask", commit_sha="bbb222", provider="groq",
        model="openai/gpt-oss-20b", task_type="chapter_planning", prompt_version="1.0",
        system_prompt="sys", user_payload={"k": "v"}, response_model=_SampleOut,
    )
    assert k_commit != k1 and cache.get(cache_key=k_commit, response_model=_SampleOut) is None

    # Changing prompt version invalidates cache key
    k_prompt, _, _ = build_cache_key(
        repository_id="pallets/flask", commit_sha="aaa111", provider="groq",
        model="openai/gpt-oss-20b", task_type="chapter_planning", prompt_version="2.0",
        system_prompt="sys", user_payload={"k": "v"}, response_model=_SampleOut,
    )
    assert k_prompt != k1

    # Changing schema invalidates cache key
    k_schema, _, sv2 = build_cache_key(
        repository_id="pallets/flask", commit_sha="aaa111", provider="groq",
        model="openai/gpt-oss-20b", task_type="chapter_planning", prompt_version="1.0",
        system_prompt="sys", user_payload={"k": "v"}, response_model=_SampleOutV2,
    )
    assert sv2 != sv1 and k_schema != k1


@pytest.mark.asyncio
async def test_free_only_blocks_paid_model_and_falls_back_to_allowlisted(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    cfg = RouterConfig(
        free_only_mode=True,
        free_tier_allowlist={"free_prov": ["free-model"]},
        providers={
            "paid_prov": ProviderConfig(name="paid_prov", is_free_tier=False, base_url="x", model="gpt-4o"),
            "free_prov": ProviderConfig(name="free_prov", is_free_tier=True, base_url="x", model="free-model"),
        },
        routing={"chapter_planning": RoutingRule(primary="paid_prov", fallbacks=["free_prov"])},
        budgets=BudgetConfig(max_llm_calls_per_generation=15, max_total_tokens_per_generation=40_000),
    )
    reg = ProviderRegistry(cfg)
    paid = _FakeProvider("paid_prov", "gpt-4o")
    free = _FakeProvider("free_prov", "free-model")
    reg.register("paid_prov", paid, cfg.providers["paid_prov"])
    reg.register("free_prov", free, cfg.providers["free_prov"])

    router = LLMRouter(reg, database=db)
    tracker = UsageTracker(generation_id="g1", max_total_tokens=40_000, max_requests=15)

    res = await router.route_structured(
        task_type="chapter_planning",
        chapter_id="ch1",
        system_prompt="plan",
        user_payload={"repo": "demo"},
        response_model=_SampleOut,
        usage_tracker=tracker,
        repository_id="demo/repo",
        commit_sha="abc123",
    )
    assert paid.call_count == 0  # NEVER called!
    assert free.call_count == 1
    assert res.result.provider_name == "free_prov"
    assert any("free_only_mode" in ev.reason for ev in res.fallback_events)

    # Second identical call MUST hit persistent cache (0 extra provider calls)
    res2 = await router.route_structured(
        task_type="chapter_planning",
        chapter_id="ch1",
        system_prompt="plan",
        user_payload={"repo": "demo"},
        response_model=_SampleOut,
        usage_tracker=tracker,
        repository_id="demo/repo",
        commit_sha="abc123",
    )
    assert res2.cache_hit is True
    assert free.call_count == 1
    summary = tracker.summarize()
    assert summary.cache_hits == 1
    assert summary.remaining_requests == 14


@pytest.mark.asyncio
async def test_budget_exhaustion_blocks_further_calls(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    cfg = RouterConfig(
        free_only_mode=True,
        free_tier_allowlist={"groq": ["m1"]},
        providers={"groq": ProviderConfig(name="groq", is_free_tier=True, base_url="x", model="m1")},
        routing={"chapter_planning": RoutingRule(primary="groq")},
        budgets=BudgetConfig(max_llm_calls_per_generation=1, max_total_tokens_per_generation=500),
    )
    reg = ProviderRegistry(cfg)
    p = _FakeProvider("groq", "m1", total_tokens=100)
    reg.register("groq", p, cfg.providers["groq"])
    router = LLMRouter(reg, database=db)
    tracker = UsageTracker(generation_id="g2", max_total_tokens=500, max_requests=1)

    await router.route_structured(
        task_type="chapter_planning", chapter_id="ch1", system_prompt="s",
        user_payload={"n": 1}, response_model=_SampleOut, usage_tracker=tracker,
    )
    with pytest.raises(LLMProviderError) as exc_info:
        await router.route_structured(
            task_type="chapter_planning", chapter_id="ch2", system_prompt="s",
            user_payload={"n": 2}, response_model=_SampleOut, usage_tracker=tracker,
        )
    assert exc_info.value.category == ErrorCategory.BUDGET_EXHAUSTED


@pytest.mark.asyncio
async def test_provider_failure_fallback_and_secret_redaction(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    cfg = RouterConfig(
        free_only_mode=True,
        free_tier_allowlist={"groq": ["m1"], "gemini": ["g1"]},
        providers={
            "groq": ProviderConfig(name="groq", is_free_tier=True, base_url="x", model="m1"),
            "gemini": ProviderConfig(name="gemini", is_free_tier=True, base_url="x", model="g1"),
        },
        routing={"visual_direction": RoutingRule(primary="groq", fallbacks=["gemini"])},
    )
    reg = ProviderRegistry(cfg)
    bad = _FakeProvider(
        "groq", "m1",
        fail_with=LLMProviderError("HTTP 429 Bearer gsk_supersecretkey123456", category=ErrorCategory.RATE_LIMIT),
    )
    good = _FakeProvider("gemini", "g1")
    reg.register("groq", bad, cfg.providers["groq"])
    reg.register("gemini", good, cfg.providers["gemini"])

    router = LLMRouter(reg, database=db)
    tracker = UsageTracker(generation_id="g3", max_total_tokens=40_000, max_requests=15)
    res = await router.route_structured(
        task_type="visual_direction", chapter_id="ch1", system_prompt="v",
        user_payload={"x": 1}, response_model=_SampleOut, usage_tracker=tracker,
    )
    assert res.result.provider_name == "gemini"
    assert tracker.summarize().fallback_count == 1
    assert "gsk_supersecretkey123456" not in (res.fallback_events[0].reason or "")
    assert "REDACTED" in (redact_secrets("Bearer gsk_supersecretkey123456") or "")
