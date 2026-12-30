"""Integration tests for Milestone 1.1: Free-Tier Integration Hardening."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from backend.config import Settings
from backend.intelligence.capabilities import ProviderConfig, RouterConfig, RoutingRule
from backend.intelligence.provider import LLMGenerationResult, LLMProvider
from backend.intelligence.provider_registry import ProviderRegistry
from backend.intelligence.rate_limiter import ProviderRateLimiter
from backend.intelligence.response_cache import LLMResponseCache, build_cache_key
from backend.intelligence.router import LLMRouter
from backend.intelligence.usage_tracker import UsageTracker
from backend.main import create_app
from backend.storage.database import RepositoryDatabase


class _Item(BaseModel):
    value: str


class _CountingProvider(LLMProvider):
    def __init__(self, name: str, model: str, headers: dict[str, str] | None = None, retry_count: int = 0) -> None:
        self._name = name
        self._model = model
        self._headers = headers or {}
        self._retry_count = retry_count
        self.calls = 0

    @property
    def provider_name(self) -> str:
        return self._name

    @property
    def model_name(self) -> str:
        return self._model

    @property
    def is_mock(self) -> bool:
        return False

    async def generate_structured(self, *, task_name, system_prompt, user_payload, response_model, max_retries=2):
        return (await self.generate_structured_with_meta(
            task_name=task_name, system_prompt=system_prompt, user_payload=user_payload,
            response_model=response_model, max_retries=max_retries,
        )).data

    async def generate_structured_with_meta(self, *, task_name, system_prompt, user_payload, response_model, max_retries=2):
        self.calls += 1
        return LLMGenerationResult(
            data=response_model.model_validate({"value": f"v{self.calls}"}),
            provider_name=self._name,
            model_name=self._model,
            raw_usage={"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30},
            latency_ms=5.0,
            retry_count=self._retry_count,
            response_headers=dict(self._headers),
        )


def test_local_openai_rejects_remote_paid_host_in_free_only_mode() -> None:
    cfg = RouterConfig(
        free_only_mode=True,
        free_tier_allowlist={"local_openai": ["*"]},
        providers={
            "local_openai": ProviderConfig(
                name="local_openai",
                is_free_tier=True,
                adapter="openai_compatible",
                base_url="https://api.openai.com/v1",
                model="gpt-4o",
            )
        },
    )
    allowed, reason = cfg.is_model_allowed_free("local_openai", "gpt-4o")
    assert allowed is False
    assert "non-local host" in (reason or "")

    cfg.providers["local_openai"].base_url = "http://127.0.0.1:11434/v1"
    allowed_local, _ = cfg.is_model_allowed_free("local_openai", "llama3")
    assert allowed_local is True


def test_rate_limit_header_duration_parsing_and_missing_headers() -> None:
    rl = ProviderRateLimiter()
    rl.configure_provider("groq", max_rpm=10, max_tpm=10_000)
    # Missing/malformed headers must not crash
    rl.ingest_rate_limit_headers("groq", {})
    rl.ingest_rate_limit_headers("groq", {"x-ratelimit-remaining-requests": "not-an-int"})
    # Groq-style duration reset header when remaining == 0 sets cooldown
    rl.ingest_rate_limit_headers(
        "groq",
        {"x-ratelimit-remaining-requests": "0", "x-ratelimit-reset-requests": "1m30s"},
    )
    ok, reason = rl.try_reserve("groq", 10)
    assert ok is False
    assert "exhausted" in (reason or "") or "cooling down" in (reason or "")


@pytest.mark.asyncio
async def test_two_successive_generations_hit_cache_without_consuming_quota(tmp_path: Path) -> None:
    db = RepositoryDatabase(tmp_path / "h.db")
    db.initialize()
    cfg = RouterConfig(
        free_only_mode=True,
        free_tier_allowlist={"groq": ["m1"]},
        providers={"groq": ProviderConfig(name="groq", is_free_tier=True, base_url="x", model="m1", max_requests_per_day=5)},
        routing={"chapter_planning": RoutingRule(primary="groq")},
    )
    reg = ProviderRegistry(cfg)
    prov = _CountingProvider("groq", "m1", headers={"x-ratelimit-remaining-requests": "4"}, retry_count=1)
    reg.register("groq", prov, cfg.providers["groq"])
    router = LLMRouter(reg, database=db)

    t1 = UsageTracker(generation_id="run1", max_total_tokens=40_000, max_requests=15)
    r1 = await router.route_structured(
        task_type="chapter_planning", chapter_id="ch1", system_prompt="sys",
        user_payload={"repo": "a/b"}, response_model=_Item, usage_tracker=t1,
        repository_id="a/b", commit_sha="sha1", prompt_version="3.2.0",
    )
    assert r1.cache_hit is False
    assert prov.calls == 1
    # Initial call (1) + internal retry_count (1) = 2 persisted day requests
    day_reqs, _ = db.get_quota_usage(provider="groq", model="m1", window_type="day", window_key=__import__("backend.intelligence.rate_limiter", fromlist=["_utc_day_key"])._utc_day_key())
    assert day_reqs == 2

    # Second identical generation hits cache and does NOT increment calls or day quota
    t2 = UsageTracker(generation_id="run2", max_total_tokens=40_000, max_requests=15)
    r2 = await router.route_structured(
        task_type="chapter_planning", chapter_id="ch1", system_prompt="sys",
        user_payload={"repo": "a/b"}, response_model=_Item, usage_tracker=t2,
        repository_id="a/b", commit_sha="sha1", prompt_version="3.2.0",
    )
    assert r2.cache_hit is True
    assert prov.calls == 1
    assert t2.summarize().cache_hits == 1
    assert t2.summarize().remaining_requests == 15


def test_bounded_cache_pruning_respects_preserve_keys(tmp_path: Path) -> None:
    db = RepositoryDatabase(tmp_path / "p.db")
    db.initialize()
    cache = LLMResponseCache(db)
    keys = []
    for i in range(5):
        ck, ih, sv = build_cache_key(
            repository_id="r/p", commit_sha=f"sha{i}", provider="groq", model="m1",
            task_type="t", prompt_version="1", system_prompt="s", user_payload={"i": i},
            response_model=_Item,
        )
        keys.append(ck)
        cache.put(
            cache_key=ck, repository_id="r/p", commit_sha=f"sha{i}", provider="groq",
            model="m1", task_type="t", prompt_version="1", input_hash=ih, schema_version=sv,
            validated_data=_Item(value=str(i)),
        )
    deleted = cache.prune(max_entries=2, max_age_days=30, preserve_keys={keys[0]})
    assert deleted == 2
    assert cache.get(cache_key=keys[0], response_model=_Item) is not None


def test_quota_snapshot_endpoint_exposes_no_secrets(tmp_path: Path) -> None:
    settings = Settings(
        github_token=None,
        database_path=tmp_path / "api.db",
        max_index_files=100,
        max_file_size_bytes=10_000,
        max_total_download_bytes=100_000,
        groq_api_key="gsk_secret_do_not_leak",
    )
    app = create_app(settings=settings)
    with TestClient(app) as client:
        resp = client.get("/api/system/quota")
        assert resp.status_code == 200
        body = resp.text
        assert "gsk_secret_do_not_leak" not in body
        data = resp.json()
        assert data["free_only_mode"] is True
        assert "budgets" in data
        assert "quotas" in data
        assert "providers" in data
