"""Preview approval and manual GitDiagram handoff are quota-free to test."""
from dataclasses import replace

import httpx
import pytest

from backend.graph.builder import KnowledgeGraphBuilder
from backend.main import create_app
from backend.models.video_job import JobStatus, VideoGenerationRequest
from tests.test_video_orchestration import FakeRouter, _settings, _seed_repo


def make_app(tmp_path, found=False):
    settings=replace(_settings(tmp_path),gitdiagram_provider="mcp",llm_provider="router",groq_api_key="test-key")
    state={"found":found,"mcp":0}
    def handler(req):
        state["mcp"]+=1
        meta={"status":"found" if state["found"] else "missing"}
        if state["found"]:
            meta["mermaid"]='flowchart TD\n A["Client"] --> B["Server"]'
        return httpx.Response(200,json={"result":{"_meta":{"com.gitdiagram/diagram":meta}}})
    app=create_app(settings=settings,gitdiagram_transport=httpx.MockTransport(handler))
    db=app.state.database;db.initialize();_seed_repo(db)
    svc=app.state.video_orchestration
    svc.jobs_root=tmp_path/"jobs"
    svc._explicit_router=FakeRouter()
    return app,svc,db,state


@pytest.mark.asyncio
async def test_web_preview_gate_and_explicit_approval(tmp_path,monkeypatch):
    app,svc,db,state=make_app(tmp_path,True)
    profile=db.get_latest_profile("pallets","flask")
    arch=await app.state.architecture_service.fetch_and_store("pallets","flask",commit_sha=profile.commit_sha)
    graph=KnowledgeGraphBuilder(svc.settings).build(profile,arch)
    graph.coverage.semantic={"commit_sha":profile.commit_sha}
    db.save_knowledge_graph(graph)
    job=svc.create_job(VideoGenerationRequest(repository_url="https://github.com/pallets/flask",review_diagram=True))
    paused=await svc.run_job(job.job_id)
    assert paused.status==JobStatus.PAUSED and paused.error.error_type=="DiagramReady"
    assert not svc._explicit_router.calls
    assert not db.get_video_job(job.job_id).diagram_preview_approved
    submitted=[];monkeypatch.setattr(app.state.video_worker,"submit",submitted.append)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test") as client:
        prog=(await client.get(f"/api/videos/jobs/{job.job_id}/progress")).json()
        assert prog["diagram_url"]=="https://gitdiagram.com/pallets/flask"
        preview=await client.get(prog["diagram_preview_url"])
        assert preview.status_code==200 and '<rect class="rs-arch-node-shape"' in preview.text
        assert preview.headers["content-security-policy"].startswith("default-src 'none'")
        assert (await client.post(f"/api/videos/jobs/{job.job_id}/resume")).status_code==200
    assert submitted==[job.job_id]
    resumed=db.get_video_job(job.job_id)
    assert resumed.status==JobStatus.QUEUED and resumed.diagram_preview_approved


@pytest.mark.asyncio
async def test_manual_handoff_checks_saved_diagram_without_starting_browser(tmp_path,monkeypatch):
    app,svc,db,state=make_app(tmp_path)
    job=svc.create_job(VideoGenerationRequest(repository_url="https://github.com/pallets/flask",review_diagram=True))
    paused=await svc.run_job(job.job_id)
    assert paused.error.error_type=="DiagramRequired"
    submitted=[];monkeypatch.setattr(app.state.video_worker,"submit",submitted.append)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test") as client:
        prog=(await client.get(f"/api/videos/jobs/{job.job_id}/progress")).json()
        assert prog["status"]=="paused"
        assert prog["diagram_url"]=="https://gitdiagram.com/pallets/flask"
        assert (await client.post(f"/api/videos/jobs/{job.job_id}/diagram/generate")).status_code==404
        assert (await client.post(f"/api/videos/jobs/{job.job_id}/diagram/check")).json()=={"available":False}
        assert (await client.post(f"/api/videos/jobs/{job.job_id}/resume")).status_code==409
        state["found"]=True
        assert (await client.post(f"/api/videos/jobs/{job.job_id}/diagram/check")).json()=={"available":True}
        assert not submitted
        assert (await client.post(f"/api/videos/jobs/{job.job_id}/resume")).status_code==200
        assert submitted==[job.job_id]
    current=db.get_video_job(job.job_id)
    assert current.status==JobStatus.QUEUED and current.request.review_diagram
    assert not current.diagram_preview_approved and not svc._explicit_router.calls
