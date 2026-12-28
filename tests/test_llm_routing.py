"""Tests for Milestone 3.1 multi-provider LLM routing, accounting, fallback, and resume."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel

from backend.config import Settings
from backend.intelligence.capabilities import (
    BudgetConfig,
    ModelCapabilities,
    ProviderConfig,
    RouterConfig,
    RoutingRule,
    load_router_config,
)
from backend.intelligence.provider import LLMProviderError
from backend.intelligence.provider_registry import ProviderRegistry
from backend.intelligence.providers.gemini_provider import GeminiProvider
from backend.intelligence.providers.groq_provider import GroqProvider
from backend.intelligence.providers.mock_provider import MockLLMProvider
from backend.intelligence.router import LLMRouter
from backend.intelligence.usage_tracker import UsageTracker, redact_secrets
from backend.main import create_app
from backend.models.generation import GenerationMode, GenerationRequest, GenerationStatus
from backend.models.repository import (
    RepositoryFile,
    RepositoryIdentity,
    RepositoryMetadata,
    RepositoryProfile,
)
from backend.models.storyboard import ChapterPlan


class _SimpleOutput(BaseModel):
    answer: str


def _make_router_settings(tmp_path: Path, **overrides) -> Settings:
    defaults = dict(
        github_token="ghp_FAKEGITHUBTOKEN12345678901234567890",
        database_path=tmp_path / "m31.db",
        max_index_files=1000,
        max_file_size_bytes=262_144,
        max_total_download_bytes=1_048_576,
        llm_provider="router",
        llm_router_config=Path("config/llm_providers.yaml"),
        groq_api_key="gsk_FAKEGROQKEY1234567890123456",
        gemini_api_key="AIzaFAKEGEMINIKEY12345678901234567890",
        gemini_model="gemini-2.5-flash",
    )
    defaults.update(overrides)
    return Settings(**defaults)


def test_yaml_config_loads_task_routing_and_isolates_missing_keys(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    cfg = load_router_config("config/llm_providers.yaml")
    assert cfg.routing["chapter_planning"].primary == "groq"
    assert cfg.routing["scriptwriting"].primary == "gemini"
    assert cfg.routing["visual_direction"].primary == "groq"

    # Missing Gemini key should NOT break Groq availability
    settings = _make_router_settings(tmp_path, gemini_api_key=None)
    registry = ProviderRegistry.from_settings(settings)
    snap = registry.availability_snapshot()
    assert snap["groq"]["available"] is True
    assert snap["gemini"]["available"] is False
    # Zero credentials leaked in snapshot
    snap_str = json.dumps(snap)
    assert "gsk_" not in snap_str
    assert "AIza" not in snap_str
    assert "ghp_" not in snap_str


def test_secret_redaction_helper() -> None:
    raw = "Failed with Authorization: Bearer secretToken123456 and gsk_abcdefghijklmnop and AIza12345678901234567890123"
    redacted = redact_secrets(raw) or ""
    assert "secretToken123456" not in redacted
    assert "gsk_abcdefghijklmnop" not in redacted
    assert "AIza12345678901234567890123" not in redacted
    assert "[REDACTED]" in redacted


@pytest.mark.asyncio
async def test_groq_and_gemini_request_formats_and_token_accounting() -> None:
    seen_groq_body: dict = {}
    seen_gemini_body: dict = {}

    def groq_handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer gsk_test123456789012"
        seen_groq_body.update(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": '{"answer": "from-groq"}'}}],
                "usage": {
                    "prompt_tokens": 100,
                    "completion_tokens": 50,
                    "total_tokens": 150,
                    "completion_tokens_details": {"reasoning_tokens": 20},
                },
            },
        )

    def gemini_handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer AIza_test12345678901234567890"
        seen_gemini_body.update(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": '{"answer": "from-gemini"}'}}],
                "usage": {"prompt_tokens": 80, "completion_tokens": 40, "total_tokens": 120},
            },
        )

    groq = GroqProvider(api_key="gsk_test123456789012", transport=httpx.MockTransport(groq_handler))
    gemini = GeminiProvider(api_key="AIza_test12345678901234567890", transport=httpx.MockTransport(gemini_handler))

    g_res = await groq.generate_structured_with_meta(
        task_name="chapter_planning",
        system_prompt="sys",
        user_payload={"x": 1},
        response_model=_SimpleOutput,
    )
    assert g_res.data.answer == "from-groq"
    assert seen_groq_body["response_format"]["type"] == "json_schema"
    assert seen_groq_body["response_format"]["json_schema"]["strict"] is True
    assert seen_groq_body["reasoning_effort"] == "low"

    m_res = await gemini.generate_structured_with_meta(
        task_name="scriptwriting",
        system_prompt="sys",
        user_payload={"x": 1},
        response_model=_SimpleOutput,
    )
    assert m_res.data.answer == "from-gemini"
    assert seen_gemini_body["response_format"]["type"] == "json_schema"
    assert seen_gemini_body["response_format"]["json_schema"]["strict"] is False
    assert "reasoning_effort" not in seen_gemini_body

    # Verify reasoning tokens are NOT double-counted when total_tokens is reported
    tracker = UsageTracker(generation_id="gen:1", max_total_tokens=1000)
    tracker.reserve("groq", 100)
    tracker.reconcile_and_record(
        provider="groq",
        model="openai/gpt-oss-20b",
        task_type="chapter_planning",
        chapter_id=None,
        estimated_tokens=100,
        raw_usage=g_res.raw_usage,
        reasoning_included_in_total=True,
        latency_ms=g_res.latency_ms,
        retry_count=0,
        status="success",
    )
    summary = tracker.summarize()
    assert summary.total_tokens == 150
    assert summary.reasoning_tokens == 20


@pytest.mark.asyncio
async def test_unsupported_schema_gracefully_downgrades_to_json_object() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        body = json.loads(request.content.decode("utf-8"))
        if calls["n"] == 1:
            assert body["response_format"]["type"] == "json_schema"
            return httpx.Response(400, text="json_schema parameter is unsupported for this model")
        assert body["response_format"]["type"] == "json_object"
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"answer": "ok"}'}}]},
        )

    groq = GroqProvider(
        api_key="gsk_test123456789012",
        max_retries=1,
        transport=httpx.MockTransport(handler),
    )
    res = await groq.generate_structured_with_meta(
        task_name="chapter_planning",
        system_prompt="sys",
        user_payload={},
        response_model=_SimpleOutput,
    )
    assert res.data.answer == "ok"
    assert calls["n"] == 2


@pytest.mark.asyncio
async def test_router_rate_limit_fallback_and_budget_enforcement() -> None:
    def groq_429(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "20"}, text="rate limit reached")

    def gemini_ok(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": '{"answer": "fallback-ok"}'}}],
                "usage": {"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30},
            },
        )

    cfg = RouterConfig(
        providers={
            "groq": ProviderConfig(name="groq", adapter="groq", base_url="https://api.groq.com/openai/v1", model="openai/gpt-oss-20b", max_retries=0),
            "gemini": ProviderConfig(name="gemini", adapter="gemini", base_url="https://generativelanguage.googleapis.com/v1beta/openai", model="gemini-2.5-flash", max_retries=0),
        },
        routing={"chapter_planning": RoutingRule(primary="groq", fallbacks=["gemini"])},
        budgets=BudgetConfig(max_total_tokens_per_generation=1000),
    )
    registry = ProviderRegistry(cfg)
    registry.register("groq", GroqProvider(api_key="gsk_123456789012", max_retries=0, transport=httpx.MockTransport(groq_429)), cfg.providers["groq"])
    registry.register("gemini", GeminiProvider(api_key="AIza12345678901234567890", max_retries=0, transport=httpx.MockTransport(gemini_ok)), cfg.providers["gemini"])

    router = LLMRouter(registry)
    tracker = UsageTracker(generation_id="gen:fb", max_total_tokens=1000)
    routed = await router.route_structured(
        task_type="chapter_planning",
        chapter_id=None,
        system_prompt="sys",
        user_payload={"a": 1},
        response_model=_SimpleOutput,
        usage_tracker=tracker,
    )
    assert routed.result.provider_name == "gemini"
    assert routed.result.data.answer == "fallback-ok"
    assert len(routed.fallback_events) == 1
    assert routed.fallback_events[0].error_category == "rate_limit"

    # Global budget exhaustion rejects requests cleanly (no mock fallback)
    tiny_tracker = UsageTracker(generation_id="gen:tiny", max_total_tokens=1)
    with pytest.raises(LLMProviderError):
        await router.route_structured(
            task_type="chapter_planning",
            chapter_id=None,
            system_prompt="system prompt longer than 1 token",
            user_payload={"a": 1},
            response_model=_SimpleOutput,
            usage_tracker=tiny_tracker,
        )


@pytest.mark.asyncio
async def test_resumable_generation_skips_checkpointed_stages(tmp_path: Path) -> None:
    call_counter = {"chapter_planning": 0, "scriptwriting": 0, "visual_direction": 0}

    class CountingMock(MockLLMProvider):
        async def generate_structured(self, *, task_name, system_prompt, user_payload, response_model, max_retries=2):
            call_counter[task_name] = call_counter.get(task_name, 0) + 1
            return await super().generate_structured(
                task_name=task_name,
                system_prompt=system_prompt,
                user_payload=user_payload,
                response_model=response_model,
                max_retries=max_retries,
            )

    cfg = RouterConfig(
        providers={
            "mock_a": ProviderConfig(name="mock_a", adapter="mock", base_url="mock", model="m-a"),
            "mock_b": ProviderConfig(name="mock_b", adapter="mock", base_url="mock", model="m-b"),
        },
        routing={
            "chapter_planning": RoutingRule(primary="mock_a", fallbacks=[]),
            "scriptwriting": RoutingRule(primary="mock_b", fallbacks=[]),
            "visual_direction": RoutingRule(primary="mock_a", fallbacks=[]),
        },
    )
    registry = ProviderRegistry(cfg)
    registry.register("mock_a", CountingMock(model_name="m-a"), cfg.providers["mock_a"])
    registry.register("mock_b", CountingMock(model_name="m-b"), cfg.providers["mock_b"])
    router = LLMRouter(registry)

    settings = _make_router_settings(tmp_path, max_llm_calls_per_generation=3)
    app = create_app(settings=settings)
    app.state.database.initialize()
    app.state.generation_service._explicit_router = router

    identity = RepositoryIdentity(owner="pallets", repo="flask", canonical_url="https://github.com/pallets/flask")
    profile = RepositoryProfile(
        identity=identity,
        commit_sha="sha-res-1",
        description="The Python micro framework.",
        metadata=RepositoryMetadata(identity=identity, default_branch="main", commit_sha="sha-res-1"),
        files=[RepositoryFile(path="src/flask/app.py", size=100, is_entrypoint=True)],
    )
    app.state.database.save_profile(profile)
    kg = app.state.graph_builder.build(profile, None)
    app.state.database.save_knowledge_graph(kg)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # First run stops partway due to max_llm_calls_per_generation=3
        r1 = await client.post("/api/repositories/pallets/flask/storyboards", json={"mode": "OVERVIEW"})
        assert r1.status_code == 200
        d1 = r1.json()
        assert d1["status"] == "partial"
        sb_id = d1["storyboard_id"]
        assert call_counter["chapter_planning"] == 1

        # Resume with higher budget: chapter_planning MUST NOT be called again!
        app.state.generation_service._settings = _make_router_settings(tmp_path, max_llm_calls_per_generation=30)
        r2 = await client.post(f"/api/storyboards/{sb_id}/resume")
        assert r2.status_code == 200
        d2 = r2.json()
        assert d2["status"] == "complete"
        assert d2["resumed_from_checkpoint"] is True
        assert call_counter["chapter_planning"] == 1
        assert d2["token_usage"]["total_requests"] > 0
        used_providers = {p["provider"] for p in d2["providers_used"]}
        assert "mock_a" in used_providers
        assert "mock_b" in used_providers
