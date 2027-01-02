"""BYOK keeps secrets out of persisted jobs and never falls back to server keys."""
from dataclasses import replace
from pathlib import Path

import httpx
import pytest

from backend.main import create_app
from backend.intelligence.provider_registry import ProviderRegistry
from backend.intelligence.usage_tracker import UsageTracker
from backend.intelligence.capabilities import load_router_config
from backend.models.video_job import VideoGenerationRequest, JobStatus
from backend.orchestration.pipeline import VideoOrchestrationService
from backend.orchestration.worker import VideoJobWorker
from backend.storage.database import RepositoryDatabase
from tests.test_video_orchestration import _settings


def test_no_aggregate_request_cap_but_token_guard_remains(tmp_path):
    cfg=load_router_config(Path("config/llm_providers.yaml"))
    assert cfg.budgets.max_llm_calls_per_generation is None
    tracker=UsageTracker(generation_id="test", max_total_tokens=100, state_path=tmp_path/"ledger.json")
    for _ in range(40):
        assert tracker.can_reserve("gemini", 1)[0]
        tracker.reserve("gemini", 1)
    resumed=UsageTracker(generation_id="test", max_total_tokens=100, state_path=tmp_path/"ledger.json")
    resumed.enable_localization_budget(additional_requests=0, additional_tokens=0)
    assert resumed.summarize().total_requests==40
    assert resumed.summarize().remaining_requests is None
    assert resumed.can_reserve("groq",1)[0]
    assert not resumed.can_reserve("groq",61)[0]


@pytest.mark.asyncio
async def test_byok_api_is_write_only_and_disables_missing_provider(tmp_path, monkeypatch):
    server_groq="gsk_server_only_fake_test_key"
    own_gemini="AQ.test_only_fake_gemini_credential"
    monkeypatch.setenv("GROQ_API_KEY", server_groq)
    settings=replace(_settings(tmp_path),llm_provider="router",groq_api_key=server_groq,
                     access_token="fake-private-test-token-0123456789")
    app=create_app(settings=settings)
    app.state.database.initialize()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test") as client:
        assert (await client.get("/api/system/credentials")).status_code==401
        client.headers["Authorization"]="Bearer "+settings.access_token
        assert (await client.get("/api/system/credentials")).json()["mode"]=="server"
        invalid=await client.put("/api/system/credentials",json={"gemini_api_key":"SECRET INVALID INPUT","free_tier_confirmed":True})
        assert invalid.status_code==400 and "SECRET INVALID INPUT" not in invalid.text
        assert (await client.put("/api/system/credentials",json={"gemini_api_key":own_gemini})).status_code==400
        saved=await client.put("/api/system/credentials",json={"gemini_api_key":own_gemini,"free_tier_confirmed":True})
        assert saved.status_code==200
        assert saved.json()=={"mode":"byok","groq_configured":False,"gemini_configured":True,
                              "github_configured":False,
                              "gemini_tts_enabled":True,"storage":"memory","free_only_mode":True}
        assert saved.headers["cache-control"]=="no-store"
        assert own_gemini not in saved.text and server_groq not in saved.text
        live=app.state.settings
        assert live.gemini_api_key==own_gemini and live.groq_api_key is None
        assert app.state.video_worker.service.settings is live
        assert app.state.video_orchestration.settings is live
        assert app.state.repository_service._settings is live
        # Updating only GitHub token preserves existing BYOK LLM keys and rebuilds repository_service.
        own_gh="ghp_test_only_fake_github_token_123456"
        gh_saved=await client.put("/api/system/credentials",json={"github_token":own_gh})
        assert gh_saved.status_code==200
        assert gh_saved.json()["github_configured"] is True
        assert gh_saved.json()["gemini_configured"] is True
        assert own_gh not in gh_saved.text
        assert app.state.settings.github_token==own_gh
        assert app.state.repository_service._settings.github_token==own_gh
        registry=ProviderRegistry.from_settings(live)
        assert not registry.get("groq").available
        assert registry.get("gemini").provider._api_key==own_gemini
        assert "gemini-Achird" in (await client.get("/api/system/narration-options")).text
        job=app.state.video_orchestration.create_job(VideoGenerationRequest(repository_url="https://github.com/psf/requests"))
        assert job.credential_mode=="byok" and own_gemini not in job.model_dump_json()
        # After restart without keys, queued BYOK jobs are paused; never billed
        # against deployment credentials automatically.
        restored=VideoOrchestrationService(settings,app.state.database,jobs_root=tmp_path/"jobs")
        worker=VideoJobWorker(restored)
        assert worker.recover_queued()==0
        assert app.state.database.get_video_job(job.job_id).status==JobStatus.PAUSED
        cleared=await client.delete("/api/system/credentials")
        assert cleared.status_code==200 and cleared.json()["mode"]=="server"
        assert app.state.settings.groq_api_key==server_groq
        assert (await client.post(f"/api/videos/jobs/{job.job_id}/resume")).status_code==409


@pytest.mark.asyncio
async def test_byok_cannot_change_keys_during_active_job(tmp_path):
    import asyncio
    settings=replace(_settings(tmp_path),llm_provider="router")
    app=create_app(settings=settings)
    app.state.database.initialize()
    task=asyncio.create_task(asyncio.sleep(20))
    app.state.video_worker._tasks["active"]=task
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test") as client:
            r=await client.put("/api/system/credentials",json={"groq_api_key":"gsk_fake_test_key_123456","free_tier_confirmed":True})
            assert r.status_code==409
            assert not app.state.settings.byok_active
    finally:
        task.cancel()
        await asyncio.gather(task,return_exceptions=True)


@pytest.mark.asyncio
async def test_local_docker_bridge_requires_explicit_private_workspace_opt_in(tmp_path):
    from dataclasses import replace
    from tests.test_video_orchestration import _settings
    settings=replace(_settings(tmp_path),llm_provider="router",groq_api_key=None,gemini_api_key=None)
    for allowed in (False,True):
        app=create_app(settings=replace(settings,local_docker_workspace=allowed))
        app.state.database.initialize()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app,client=("172.19.0.1",10000)),base_url="http://test") as client:
            response=await client.get("/api/system/credentials")
            assert response.status_code==(200 if allowed else 403)
