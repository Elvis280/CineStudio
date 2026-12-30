"""Check missing-diagram recovery and independent concurrent retrieval offline."""
import asyncio
import base64
from dataclasses import replace

import httpx
import pytest

from backend.architecture.architecture_service import ArchitectureService, diagram_ready
from backend.main import create_app
from backend.models.video_job import JobStatus, VideoGenerationRequest, StageName, StageStatus
from backend.orchestration.pipeline import VideoOrchestrationService
from backend.storage.database import RepositoryDatabase
from backend.ingestion.repository_indexer import RepositoryIndexer
from backend.ingestion.github_client import GitHubClient
from backend.intelligence.semantic_analysis import analyze_profile, SemanticLimits
from backend.graph.builder import KnowledgeGraphBuilder
from backend.models.repository import RepositoryFile
from backend.models.architecture import ArchitectureArtifact, ArchitectureComponent, ArchitectureProviderStatus
from tests.test_video_orchestration import FakeRouter, _settings, _seed_repo


@pytest.mark.asyncio
async def test_missing_diagram_pauses_before_llm_then_check_replaces_cache(tmp_path, monkeypatch):
    settings = replace(_settings(tmp_path), gitdiagram_provider="mcp",
                       llm_provider="router", groq_api_key="test-key")
    found = False
    requests = []
    def handler(request):
        requests.append(request.url)
        meta = {"status": "found" if found else "missing", "diagramUrl": "https://gitdiagram.com/pallets/flask"}
        if found:
            meta["mermaid"] = 'flowchart TD\n A["Client"] --> B["Server"]'
        return httpx.Response(200, json={"result": {"_meta": {"com.gitdiagram/diagram": meta}}})
    transport = httpx.MockTransport(handler)
    app = create_app(settings=settings, gitdiagram_transport=transport)
    db = app.state.database
    db.initialize()
    _seed_repo(db)
    svc = app.state.video_orchestration
    svc.jobs_root = tmp_path / "jobs"
    router = FakeRouter()
    svc._explicit_router = router
    job = svc.create_job(VideoGenerationRequest(repository_url="https://github.com/pallets/flask"))
    result = await svc.run_job(job.job_id)
    assert result.status == JobStatus.PAUSED and result.error.error_type == "DiagramRequired"
    assert not router.calls
    assert svc.get_progress(job.job_id).diagram_url == "https://gitdiagram.com/pallets/flask"
    assert db.get_video_job(job.job_id).locked_by is None
    assert db.get_job_stages(job.job_id)[0].status == StageStatus.COMPLETED
    assert not diagram_ready(db.get_latest_architecture(job.owner,job.repo,result.commit_sha))
    submitted = []
    monkeypatch.setattr(app.state.video_worker, "submit", submitted.append)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test") as client:
        assert (await client.post(f"/api/videos/jobs/{job.job_id}/resume")).status_code == 409
        check = await client.post(f"/api/videos/jobs/{job.job_id}/diagram/check")
        assert check.json() == {"available": False}
        found = True
        check = await client.post(f"/api/videos/jobs/{job.job_id}/diagram/check")
        assert check.json() == {"available": True}
        assert diagram_ready(db.get_latest_architecture(job.owner,job.repo,result.commit_sha))
        assert (await client.post(f"/api/videos/jobs/{job.job_id}/resume")).status_code == 200
        assert submitted == [job.job_id]
    assert len(requests) == 3


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", ["mcp", "disabled"])
async def test_local_diagram_cannot_satisfy_required_gate(tmp_path, monkeypatch, provider):
    settings = replace(_settings(tmp_path), gitdiagram_provider=provider, llm_provider="router", groq_api_key="test-key")
    transport = httpx.MockTransport(lambda req: httpx.Response(200,json={"result":{"_meta":{"com.gitdiagram/diagram":{"status":"missing"}}}}))
    app=create_app(settings=settings,gitdiagram_transport=transport)
    db=app.state.database; db.initialize(); _seed_repo(db)
    svc=app.state.video_orchestration
    svc.jobs_root=tmp_path/"jobs"
    svc._explicit_router=FakeRouter()
    job=svc.create_job(VideoGenerationRequest(repository_url="https://github.com/pallets/flask"))
    profile=db.get_latest_profile("pallets","flask")
    local=ArchitectureArtifact(
        artifact_id="local-test", identity=profile.identity,
        requested_commit_sha=profile.commit_sha, provider_name="reposketch_knowledge_graph",
        provider_status=ArchitectureProviderStatus.AVAILABLE,
        mermaid_source='flowchart TD\n A["Local"]', components=[ArchitectureComponent(id="a",name="Local")],
    )
    db.save_architecture(local)
    assert not diagram_ready(local)
    assert (await svc.run_job(job.job_id)).status==JobStatus.PAUSED
    submitted=[]
    monkeypatch.setattr(app.state.video_worker,"submit",submitted.append)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test") as client:
        assert (await client.post(f"/api/videos/jobs/{job.job_id}/resume?without_diagram=true")).status_code==409
        assert (await client.post(f"/api/videos/jobs/{job.job_id}/resume")).status_code==409
        assert (await client.post("/api/repositories/pallets/flask/architecture/local")).status_code==404
    assert db.get_video_job(job.job_id).status==JobStatus.PAUSED
    assert not submitted and not svc._explicit_router.calls


@pytest.mark.asyncio
async def test_initial_index_reads_overlap(tmp_path):
    settings=_settings(tmp_path)
    db=RepositoryDatabase(settings.database_path);db.initialize();_seed_repo(db)
    profile=db.get_latest_profile("pallets","flask")
    active=0; peak=0
    async def handler(request):
        nonlocal active,peak
        active+=1;peak=max(peak,active)
        await asyncio.sleep(0.02)
        active-=1
        path=request.url.path
        if path.endswith("/languages"):
            return httpx.Response(200,json={"Python":100})
        if path.endswith("/readme"):
            return httpx.Response(404)
        return httpx.Response(200,json={"tree":[],"truncated":False})
    async with GitHubClient(settings,transport=httpx.MockTransport(handler)) as client:
        await RepositoryIndexer(settings,client).index_repository(profile.identity,preloaded_metadata=profile.metadata)
    assert peak==3


@pytest.mark.asyncio
async def test_semantic_parallelism_preserves_file_and_byte_limits(tmp_path):
    settings=_settings(tmp_path)
    db=RepositoryDatabase(settings.database_path);db.initialize();_seed_repo(db)
    profile=db.get_latest_profile("pallets","flask")
    source=b"def greet():\n    return 'hello'\n"
    profile.files=[RepositoryFile(path=f"src/file{i}.py",size=len(source)) for i in range(8)]
    kg=KnowledgeGraphBuilder(settings).build(profile)
    active=0;peak=0;calls=[]
    async def handler(request):
        nonlocal active,peak
        calls.append(request);active+=1;peak=max(peak,active)
        await asyncio.sleep(0.02)
        active-=1
        return httpx.Response(200,json={"encoding":"base64","size":len(source),"content":base64.b64encode(source).decode()})
    result=await analyze_profile(profile,kg,settings,db,limits=SemanticLimits(max_files=6,max_bytes=30000,max_file_bytes=10000),
                                 transport=httpx.MockTransport(handler))
    assert 1 < peak <= 4
    assert len(calls)==6 and result["files_analyzed"]==6 and result["source_bytes"]<=30000
    assert all(req.url.params.get("ref")==profile.commit_sha for req in calls)


@pytest.mark.asyncio
async def test_provider_outage_is_not_misreported_as_missing_diagram(tmp_path):
    settings=replace(_settings(tmp_path),gitdiagram_provider="mcp")
    db=RepositoryDatabase(settings.database_path); db.initialize(); _seed_repo(db)
    router=FakeRouter()
    svc=VideoOrchestrationService(settings,db,jobs_root=tmp_path/"jobs",llm_router=router,
        architecture_service=ArchitectureService(settings,db,transport=httpx.MockTransport(lambda req:httpx.Response(503))))
    job=svc.create_job(VideoGenerationRequest(repository_url="https://github.com/pallets/flask"))
    from backend.architecture.provider import ArchitectureProviderError
    with pytest.raises(ArchitectureProviderError):
        await svc.run_job(job.job_id)
    result=db.get_video_job(job.job_id)
    assert result.status==JobStatus.PAUSED and result.error.error_type=="DiagramUnavailable"
    assert not router.calls
