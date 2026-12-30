"""Safety and readiness regression tests for the local single-user app."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from dataclasses import replace
import pytest
import httpx
from backend.main import create_app
from backend.storage.database import RepositoryDatabase
from backend.intelligence.rate_limiter import ProviderRateLimiter
from backend.intelligence.usage_tracker import UsageTracker
from backend.orchestration.worker import VideoJobWorker
from backend.orchestration.pipeline import VideoOrchestrationService
from backend.models.video_job import VideoGenerationRequest
from tests.test_video_orchestration import _settings

@pytest.mark.asyncio
async def test_atomic_quota_for_shared_limiter_and_distinct_connections(tmp_path):
    import asyncio
    shared=RepositoryDatabase(tmp_path/"shared.db");shared.initialize()
    limiter=ProviderRateLimiter(shared)
    limiter.configure_provider("groq",max_rpm=2,max_tpm=10000,max_rpd=10)
    results=await asyncio.gather(*[limiter.try_reserve_async("groq",50,model="m1") for _ in range(8)])
    assert sum(ok for ok,_ in results)==2

    session_db = RepositoryDatabase(tmp_path / "quotas.db")
    session_db.initialize()
    def try_one(_):
        limiter=ProviderRateLimiter(session_db)
        limiter.configure_provider("groq",max_rpm=3,max_tpm=10000,max_rpd=100)
        return limiter.try_reserve("groq",10,model="m")[0]
    with ThreadPoolExecutor(max_workers=8) as pool:
        assert sum(pool.map(try_one,range(8)))==3

def test_resume_ledger_counts_inflight_reservation(tmp_path):
    path=tmp_path/"ledger.json"
    first=UsageTracker(generation_id="job",max_requests=1,max_total_tokens=100,state_path=path)
    first.reserve("groq",40)
    after=UsageTracker(generation_id="job",max_requests=1,max_total_tokens=100,state_path=path)
    assert not after.can_reserve("groq",1)[0]
    assert after.summarize().remaining_requests==0
    assert after.summarize().remaining_tokens==60
    after.enable_localization_budget(additional_requests=2,additional_tokens=60)
    assert after.summarize().remaining_requests==2 and after.summarize().remaining_tokens==120
    after.reserve("groq",40)
    after.enable_localization_budget(additional_requests=2,additional_tokens=60)
    assert after.summarize().remaining_requests==1
    assert after.summarize().remaining_tokens==80

@pytest.mark.asyncio
async def test_optional_access_gate_and_session(tmp_path):
    app=create_app(settings=replace(_settings(tmp_path),access_token="test-only-token-that-is-long-enough"))
    app.state.database.initialize()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test") as client:
        assert (await client.get("/health")).status_code==200
        assert (await client.get("/api/videos/jobs")).status_code==401
        assert (await client.post("/api/session",json={"token":"incorrect"})).status_code==401
        res=await client.post("/api/session",json={"token":"test-only-token-that-is-long-enough"})
        assert res.status_code==200 and "HttpOnly" in res.headers["set-cookie"]
        assert "test-only-token-that-is-long-enough" not in res.headers["set-cookie"]
        assert (await client.get("/api/videos/jobs")).status_code==200
        assert (await client.post("/api/videos/jobs",headers={"sec-fetch-site":"cross-site"},json={})).status_code==403
        await client.delete("/api/session")
        assert (await client.get("/api/videos/jobs")).status_code==401

def test_queued_jobs_recovered_without_restarting_completed(tmp_path,monkeypatch):
    settings=replace(_settings(tmp_path),llm_provider="router",groq_api_key="fake-test-key")
    db=RepositoryDatabase(settings.database_path);db.initialize()
    svc=VideoOrchestrationService(settings,db,jobs_root=tmp_path/"jobs")
    job=svc.create_job(VideoGenerationRequest(repository_url="https://github.com/pallets/flask"))
    worker=VideoJobWorker(svc)
    found=[]
    monkeypatch.setattr(worker,"submit",found.append)
    assert worker.recover_queued()==1
    assert found==[job.job_id]

@pytest.mark.asyncio
async def test_real_http_adapter_retry_checks_remaining_request_budget(tmp_path):
    import json
    from backend.intelligence.capabilities import RouterConfig,ProviderConfig,RoutingRule
    from backend.intelligence.provider_registry import ProviderRegistry
    from backend.intelligence.providers.groq_provider import GroqProvider
    from backend.intelligence.router import LLMRouter
    from backend.intelligence.provider import LLMProviderError
    from pydantic import BaseModel
    class Out(BaseModel):
        answer: str
    calls=[]
    def handler(req):
        calls.append(json.loads(req.content))
        return httpx.Response(400,text="json_schema parameter is unsupported for this model")
    cfg=RouterConfig(free_only_mode=True,free_tier_allowlist={"groq":["openai/gpt-oss-20b"]},
        providers={"groq":ProviderConfig(name="groq",adapter="groq",base_url="https://api.groq.com/openai/v1",
            model="openai/gpt-oss-20b",max_retries=2,is_free_tier=True)},
        routing={"chapter_planning":RoutingRule(primary="groq")})
    reg=ProviderRegistry(cfg)
    reg.register("groq",GroqProvider(api_key="TEST-ONLY",max_retries=2,transport=httpx.MockTransport(handler)),cfg.providers["groq"])
    db=RepositoryDatabase(tmp_path/"r.db");db.initialize()
    tracker=UsageTracker(generation_id="retry",max_requests=1,max_total_tokens=40000)
    with pytest.raises(LLMProviderError):
        await LLMRouter(reg,database=db).route_structured(task_type="chapter_planning",chapter_id=None,
            system_prompt="test",user_payload={},response_model=Out,usage_tracker=tracker)
    assert len(calls)==1
    assert 0<calls[0]["max_tokens"]<=2048
    assert tracker.summarize().remaining_requests==0


@pytest.mark.asyncio
async def test_public_mode_fails_closed_and_preserves_protected_routes(tmp_path):
    settings=replace(_settings(tmp_path),public_deployment=True)
    with pytest.raises(ValueError,match="strong access token"):
        create_app(settings=settings)
    settings=replace(settings,access_token="deployment-test-token-not-a-secret",secure_session_cookie=True,
                     gemini_api_key="fake",llm_provider="disabled")
    with pytest.raises(ValueError,match="free tier"):
        create_app(settings=settings)
    settings=replace(settings,free_tier_confirmed=True)
    app=create_app(settings=settings); app.state.database.initialize()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="https://test") as client:
        assert (await client.get("/openapi.json")).status_code==404
        assert (await client.get("/api/videos/jobs")).status_code==401
        auth={"Authorization":"Bearer deployment-test-token-not-a-secret"}
        assert (await client.get("/api/videos/jobs",headers=auth)).json()==[]
        login=await client.post("/api/session",json={"token":settings.access_token})
        assert "Secure" in login.headers["set-cookie"] and "HttpOnly" in login.headers["set-cookie"]
        # An enabled Gemini voice must have a local alignment model.
        disabled=replace(settings,gemini_tts_free_tier=True,gemini_tts_whisper_model=str(tmp_path/"missing.pt"))
        app2=create_app(settings=disabled); app2.state.database.initialize()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app2),base_url="https://test") as c2:
            assert (await c2.get("/api/system/readiness",headers=auth)).status_code==503
