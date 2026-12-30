"""Automated tests for Milestone 9: End-to-End Video Orchestration, Locking, Checkpoints, API & CLI."""

from __future__ import annotations

from pathlib import Path
import json
from unittest.mock import patch

import httpx
import pytest

from backend.audio.provider import AudioProvider, SynthesisResult
from backend.config import Settings
from backend.main import create_app
from backend.models.architecture import ArchitectureArtifact, ArchitectureComponent, ArchitectureConnection
from backend.models.audio import TimingProvenance, VoiceConfig, WordTiming
from backend.models.repository import IndexingStatus, RepositoryIdentity, RepositoryMetadata, RepositoryProfile
from backend.models.video_job import JobStatus, StageStatus, VideoGenerationRequest
from backend.orchestration.pipeline import VideoOrchestrationService
from backend.storage.database import RepositoryDatabase


class FakeTTS(AudioProvider):
    name = "fake_tts"

    async def synthesize(self, text: str, voice_config: VoiceConfig, *, timeout_seconds: float = 45.0) -> SynthesisResult:
        words = [
            WordTiming(word=w, start_seconds=i * 0.25, end_seconds=i * 0.25 + 0.2, duration_seconds=0.2, provenance=TimingProvenance.EDGE_TTS_WORD_BOUNDARY)
            for i, w in enumerate(text.split()[:12])
        ]
        return SynthesisResult(audio_bytes=b"FAKE_MP3" * 20, audio_format="mp3", word_timings=words, timing_provenance=TimingProvenance.EDGE_TTS_WORD_BOUNDARY)


class FakeRoutedResult:
    def __init__(self, data, provider="gemini", model="gemini-3.5-flash-lite"):
        self.data = data
        self.provider_name = provider
        self.model_name = model
        self.is_mock = True


class FakeRoutedEnvelope:
    def __init__(self, data):
        self.result = FakeRoutedResult(data)
        self.fallback_events = []


class FakeRouter:
    def __init__(self):
        self.calls = []

    async def route_structured(self, *, task_type, chapter_id, system_prompt, user_payload, response_model, usage_tracker, **kwargs):
        self.calls.append((task_type, chapter_id))
        if task_type == "chapter_planning":
            data = response_model.model_validate({
                "title": "Demo Overview",
                "summary": "How the demo app handles requests.",
                "narrative_thread": "Follow one request end to end.",
                "opening_question": "How does a request reach your code?",
                "chapters": [
                    {
                        "chapter_id": "ch1",
                        "order": 1,
                        "title": "Intro",
                        "learning_objective": "Understand why this library exists.",
                        "template": "mascot_intro",
                        "evidence_ids": ["ev:doc:readme"],
                    },
                    {
                        "chapter_id": "ch2",
                        "order": 2,
                        "title": "Request Flow",
                        "learning_objective": "Trace how a request moves through dispatch.",
                        "template": "user_flow",
                        "evidence_ids": ["ev:doc:readme"],
                    },
                ],
            })
        elif task_type == "visual_direction":
            tpl = user_payload.get("template")
            payload = {
                "character_gesture": "pointRight" if tpl == "user_flow" else "present",
                "character_expression": "focused",
                "visual_beats": [
                    {"trigger_phrase": "client hits", "start_offset_ratio": 0.15, "action": "reveal", "title": "Incoming Request", "detail": "Client calls the demo app", "target_step_index": 0, "character_gesture": "present"},
                    {"trigger_phrase": "routing layer", "start_offset_ratio": 0.55, "action": "highlight", "title": "Route Dispatch", "detail": "Matches handler cleanly", "target_step_index": 1, "character_gesture": "pointRight"},
                ],
            }
            if tpl == "user_flow":
                payload["flow_steps"] = [
                    {"label": "Client Hit", "doodle": "browser", "description": "Incoming HTTP call"},
                    {"label": "Route Match", "doodle": "network", "description": "Select view handler"},
                    {"label": "Handler Reply", "doodle": "success", "description": "Return HTTP response"},
                ]
            data = response_model.model_validate(payload)
        else:
            data = response_model.model_validate({
                "narration_paragraphs": [
                    "When a client hits the demo app, the server dispatches the request through a clean routing layer so that your handler stays focused on business logic instead of raw HTTP parsing."
                ],
                "trigger_phrase": "routing layer",
                "evidence_ids": ["ev:doc:readme"],
            })
        return FakeRoutedEnvelope(data)


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        github_token=None,
        database_path=tmp_path / "jobs.db",
        max_index_files=100,
        max_file_size_bytes=10_000,
        max_total_download_bytes=100_000,
        gitdiagram_provider="disabled",
    )


def _seed_repo(db: RepositoryDatabase) -> None:
    ident = RepositoryIdentity(owner="pallets", repo="flask", canonical_url="https://github.com/pallets/flask")
    db.save_profile(RepositoryProfile(
        identity=ident,
        commit_sha="49943b5a9441",
        status=IndexingStatus.COMPLETE,
        description="Lightweight Python WSGI web framework.",
        readme="# Flask\nLightweight WSGI web framework.",
        metadata=RepositoryMetadata(identity=ident, default_branch="main", commit_sha="49943b5a9441"),
    ))


def test_job_persistence_atomic_lock_and_crash_recovery(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    db = RepositoryDatabase(settings.database_path)
    db.initialize()
    svc = VideoOrchestrationService(settings, db, jobs_root=tmp_path / "jobs", skip_render=True)
    job = svc.create_job(VideoGenerationRequest(repository_url="https://github.com/pallets/flask"))
    assert job.status == JobStatus.QUEUED

    assert db.claim_video_job(job.job_id, "worker_a") is True
    assert db.claim_video_job(job.job_id, "worker_b") is False  # locked!

    paused = db.mark_interrupted_jobs_paused()
    assert paused == 1
    recovered = db.get_video_job(job.job_id)
    assert recovered.status == JobStatus.PAUSED
    assert recovered.locked_by is None

    # Cancel prevents claiming
    svc.request_cancel(job.job_id)
    assert db.claim_video_job(job.job_id, "worker_c") is False


@pytest.mark.asyncio
async def test_full_mocked_orchestration_and_checkpoint_reuse(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    db = RepositoryDatabase(settings.database_path)
    db.initialize()
    _seed_repo(db)
    profile=db.get_latest_profile("pallets","flask")
    db.save_architecture(ArchitectureArtifact(
        artifact_id="gitdiagram-test", identity=profile.identity, requested_commit_sha=profile.commit_sha,
        provider_name="gitdiagram_mcp", mermaid_source='flowchart TD\n A["Client"] --> B["Server"]',
        components=[ArchitectureComponent(id="a",name="Client",mermaid_node_id="A"),
                    ArchitectureComponent(id="b",name="Server",mermaid_node_id="B")],
        connections=[ArchitectureConnection(id="ab",source_component_id="a",target_component_id="b",label="sends request")],
    ))

    router = FakeRouter()
    svc = VideoOrchestrationService(
        settings, db, jobs_root=tmp_path / "jobs",
        audio_provider=FakeTTS(), llm_router=router, skip_render=True,
        source_fixture=lambda profile: json.loads(Path("tests/fixtures/flask_request_flow_excerpts.json").read_text(encoding="utf-8")),
    )
    job = svc.create_job(VideoGenerationRequest(repository_url="https://github.com/pallets/flask"))
    observed=[]
    def check_running(message):
        if "starting..." in message:
            active=db.get_video_job(job.job_id)
            observed.append((active.status,active.locked_by))
            assert not db.claim_video_job(job.job_id,"duplicate-worker")
    svc._on_progress=check_running

    # Interrupt after all text generation, then reconstruct a fresh process
    # and verify the entire workflow resumes from disk rather than rerouting.
    with patch("backend.orchestration.pipeline.synthesize_audio", side_effect=RuntimeError("fixture interruption")):
        with pytest.raises(RuntimeError, match="fixture interruption"):
            await svc.run_job(job.job_id, worker_id="w0")
    assert len(router.calls) == 5
    db = RepositoryDatabase(settings.database_path)
    db.initialize()
    assert db.get_video_job(job.job_id).status == JobStatus.FAILED
    assert db.get_video_job(job.job_id).locked_by is None
    assert db.requeue_video_job(job.job_id)
    observed.clear()
    svc = VideoOrchestrationService(
        settings, db, jobs_root=tmp_path / "jobs",
        audio_provider=FakeTTS(), llm_router=router, skip_render=True,
        source_fixture=lambda profile: json.loads(Path("tests/fixtures/flask_request_flow_excerpts.json").read_text(encoding="utf-8")),
        on_progress=check_running,
    )

    with (
        patch("backend.orchestration.media_stages.probe_audio_duration", return_value=3.0),
        patch("backend.orchestration.pipeline.subprocess.run"),
        patch("backend.orchestration.pipeline.build_composition_with_node", return_value={"scene_count": 2}),
    ):
        done = await svc.run_job(job.job_id, worker_id="w1")
        assert observed and all(s==JobStatus.RUNNING and lock=="w1" for s,lock in observed)
        assert db.get_video_job(job.job_id).locked_by is None
        assert done.status in {JobStatus.COMPLETED, JobStatus.COMPLETED_WITH_WARNINGS}
        manifest_path = Path(done.output_dir) / "manifest.json"
        assert manifest_path.exists()
        assert (Path(done.output_dir) / "storyboard" / "storyboard.json").exists()
        assert (Path(done.output_dir) / "storyboard" / "narration.md").exists()
        assert (Path(done.output_dir) / "video" / "final.srt").exists()
        calls_first = len(router.calls)
        assert calls_first == 5  # 1 plan + 2 chapters (scriptwriting + visual_direction)

        # Resume MUST reuse completed stage checkpoints without repeating LLM calls
        resumed = await svc.run_job(job.job_id, worker_id="w2")
        assert resumed.status in {JobStatus.COMPLETED, JobStatus.COMPLETED_WITH_WARNINGS}
        assert len(router.calls) == calls_first


@pytest.mark.asyncio
async def test_video_jobs_api_endpoints(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    app = create_app(settings=settings, audio_provider=FakeTTS())
    db: RepositoryDatabase = app.state.database
    db.initialize()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r_bad = await client.post("/api/videos/jobs", json={"repository_url": "not-a-url"})
        assert r_bad.status_code == 400
        no_key = await client.post("/api/videos/jobs", json={"repository_url": "https://github.com/psf/requests"})
        assert no_key.status_code==400 and "Settings" in no_key.text
        assert (await client.get("/api/videos/jobs/missing/studio")).status_code==404
        svc=app.state.video_orchestration
        with pytest.raises(ValueError,match="overview"):
            svc.create_job(VideoGenerationRequest(repository_url="https://github.com/psf/requests",video_type="component_deep_dive"))
        with pytest.raises(ValueError,match="stickman"):
            svc.create_job(VideoGenerationRequest(repository_url="https://github.com/psf/requests",character_style="detailed_mascot"))

        r_404 = await client.get("/api/videos/jobs/nonexistent")
        assert r_404.status_code == 404

        r_list = await client.get("/api/videos/jobs")
        assert r_list.status_code == 200
        assert isinstance(r_list.json(), list)


@pytest.mark.asyncio
@pytest.mark.parametrize("scene_seconds", [5.0, 120.0])
async def test_content_drives_overview_duration(tmp_path, scene_seconds):
    """Short and long real-mode curricula keep every scene and original word timing."""
    from backend.models.repository import Technology

    settings = _settings(tmp_path)
    db = RepositoryDatabase(settings.database_path)
    db.initialize()
    _seed_repo(db)
    profile = db.get_latest_profile("pallets", "flask")
    profile.technologies = [Technology(name="Python", category="language",
        source_file="github:languages", evidence="Python source", confidence=1)]
    db.save_profile(profile)
    db.save_architecture(ArchitectureArtifact(
        artifact_id="gitdiagram-test", identity=profile.identity, requested_commit_sha=profile.commit_sha,
        provider_name="gitdiagram_mcp", mermaid_source='flowchart TD\n A["Client"] --> B["Server"]',
        components=[ArchitectureComponent(id="a",name="Client",mermaid_node_id="A"),
                    ArchitectureComponent(id="b",name="Server",mermaid_node_id="B")],
        connections=[ArchitectureConnection(id="ab",source_component_id="a",target_component_id="b",label="sends request")],
    ))

    class RealCurriculumRouter(FakeRouter):
        async def route_structured(self, **kwargs):
            if kwargs["chapter_id"] == "gitdiagram_roles_0":
                self.calls.append((kwargs["task_type"], kwargs["chapter_id"]))
                result = FakeRoutedEnvelope(kwargs["response_model"].model_validate({"components": [
                    {"component_id": "a", "narration": "The Client sends a request to the Server.", "evidence_ids": ["ev:arch:gitdiagram"]},
                    {"component_id": "b", "narration": "The Server receives the request from the Client and handles it.", "evidence_ids": ["ev:arch:gitdiagram"]},
                ]}))
                result.result.is_mock = False
                return result
            if kwargs["chapter_id"] == "technology_choices":
                self.calls.append((kwargs["task_type"], kwargs["chapter_id"]))
                result = FakeRoutedEnvelope(kwargs["response_model"].model_validate({"technologies": [
                    {"name": "Python", "role": "Python implements the request handling logic.", "evidence_ids": ["ev:tech:0"]},
                ]}))
                result.result.is_mock = False
                return result
            result = await super().route_structured(**kwargs)
            result.result.is_mock = False
            if kwargs["task_type"] == "chapter_planning":
                plan = result.result.data.model_dump()
                plan["chapters"].append({"chapter_id":"optional_example","order":3,
                    "title":"Dispatch example","learning_objective":"Understand dispatch",
                    "template":"problem_solution","evidence_ids":["ev:doc:readme"]})
                result.result.data = kwargs["response_model"].model_validate(plan)
            elif kwargs["task_type"] == "visual_direction" and kwargs["user_payload"].get("template") == "problem_solution":
                visual = result.result.data.model_dump()
                visual.update(problem_title="Raw HTTP parsing",problem_text="A client needs to select a handler.",
                    problem_items=["Incoming call"],solution_title="Routing layer",
                    solution_text="Dispatch through the router.",solution_items=["Select view handler"])
                result.result.data = kwargs["response_model"].model_validate(visual)
            return result

    router = RealCurriculumRouter()
    svc = VideoOrchestrationService(settings, db, jobs_root=tmp_path / "jobs",
        audio_provider=FakeTTS(), llm_router=router, skip_render=True,
        source_fixture=lambda profile: json.loads(Path("tests/fixtures/flask_request_flow_excerpts.json").read_text(encoding="utf-8")))
    job = svc.create_job(VideoGenerationRequest(repository_url="https://github.com/pallets/flask"))
    # The optional example must survive even when synthesized audio is longer than six minutes.
    def duration(path):
        return scene_seconds * 7 if Path(path).name == "narration.mp3" else scene_seconds
    with (
        patch("backend.orchestration.media_stages.probe_audio_duration", side_effect=duration),
        patch("backend.orchestration.pipeline.subprocess.run") as run,
        patch("backend.orchestration.pipeline.build_composition_with_node", return_value={"scene_count": 7}),
    ):
        done = await svc.run_job(job.job_id)
        assert done.status in {JobStatus.COMPLETED, JobStatus.COMPLETED_WITH_WARNINGS}
        path = Path(done.output_dir)
        storyboard = json.loads((path / "storyboard/storyboard.json").read_text())
        assert any(ch["chapter_id"] == "gitdiagram_tour" for ch in storyboard["chapters"])
        assert any(ch["chapter_id"] == "technology_choices" for ch in storyboard["chapters"])
        tour = next(ch for ch in storyboard["chapters"] if ch["chapter_id"] == "gitdiagram_tour")
        tech = next(ch for ch in storyboard["chapters"] if ch["chapter_id"] == "technology_choices")
        texts = [seg["text"] for sc in tour["scenes"] for seg in sc["narration"]]
        assert any("receives the request from the Client" in text for text in texts)
        assert all("incoming connections" not in text for text in texts)
        assert "implements the request handling logic" in tech["scenes"][0]["narration"][0]["text"]
        assert ("scriptwriting", "technology_choices") in router.calls
        assert ("scriptwriting", "gitdiagram_roles_0") in router.calls
        records = json.loads((path / "audio/audio_records.json").read_text())
        assert any(r["chapter_id"] == "optional_example" for r in records)
        assert len(records) == sum(len(ch["scenes"]) for ch in storyboard["chapters"])
        assert all(r["audio_duration_seconds"] == scene_seconds for r in records)
        assert not any("atempo" in str(c) for c in run.call_args_list)
        intro = records[0]
        assert intro["word_timings"][1]["start_seconds"] - intro["word_timings"][0]["start_seconds"] == pytest.approx(0.25)


@pytest.mark.asyncio
async def test_render_stage_stops_worker_on_cancel(tmp_path):
    import asyncio
    import threading
    import time

    from backend.orchestration.media_stages import render_video

    started = threading.Event()
    stopped = threading.Event()

    def fake_renderer(*, comp_dir, output_mp4, is_cancelled):
        assert comp_dir == tmp_path
        assert output_mp4 == tmp_path / "final.mp4"
        started.set()
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and not is_cancelled():
            time.sleep(0.005)
        if is_cancelled():
            stopped.set()
            raise RuntimeError("Cancelled")
        raise AssertionError("Render cancellation was not forwarded")

    with patch("backend.orchestration.media_stages.render_with_hyperframes", side_effect=fake_renderer):
        task = asyncio.create_task(render_video(tmp_path, tmp_path / "final.mp4", is_cancelled=lambda: False))
        assert await asyncio.to_thread(started.wait, 2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert stopped.is_set()

def test_live_renderer_progress_reads_last_valid_event_and_reports_frames(tmp_path: Path) -> None:
    from datetime import datetime, timezone, timedelta
    from backend.models.video_job import StageExecutionResult, StageName
    from backend.orchestration.render_bridge import read_render_progress
    settings = _settings(tmp_path)
    db = RepositoryDatabase(settings.database_path); db.initialize()
    svc = VideoOrchestrationService(settings, db, jobs_root=tmp_path / "jobs", skip_render=True)
    job = svc.create_job(VideoGenerationRequest(repository_url="https://github.com/pallets/flask"))
    assert db.claim_video_job(job.job_id, "progress-test")
    job = db.get_video_job(job.job_id)
    job.current_stage = StageName.HYPERFRAMES_RENDERING
    db.save_video_job(job)
    db.save_job_stage(StageExecutionResult(job_id=job.job_id, stage=StageName.HYPERFRAMES_RENDERING,
                                          status=StageStatus.RUNNING,
                                          started_at=datetime.now(timezone.utc) - timedelta(seconds=100)))
    log = Path(job.output_dir) / "composition/render.log"
    assert read_render_progress(log) is None
    log.parent.mkdir(parents=True)
    log.write_text("unrelated log\n" + "x" * 70000 + "\n" +
                   '@hf-progress {"code":"capture","done":500,"total":1000,"pct":47}\n' +
                   '@hf-progress {"code":"capture","done":900,"total":1000,"pct":150}\n' +
                   '@hf-progress {"code":"capture","done":', encoding="utf-8")
    # A partial write and invalid event cannot replace the last measured status.
    actual = svc.get_progress(job.job_id)
    assert actual.render_progress.frames_done == 500
    assert actual.render_progress.frames_total == 1000
    assert actual.render_progress.percent == 47
    assert actual.render_progress.phase == "Capturing frames"
    assert 95 <= actual.render_progress.estimated_capture_seconds_remaining <= 105
    assert actual.active_stage_elapsed_seconds >= 95
    log.write_text('@hf-progress {"code":"assemble","done":5.3,"total":10,"pct":95}\n', encoding="utf-8")
    result = read_render_progress(log, 200)
    assert result.phase == "Assembling MP4"
    assert result.percent == 95 and result.frames_total is None
    assert result.estimated_capture_seconds_remaining is None
    job.status = JobStatus.PAUSED
    db.save_video_job(job)
    assert svc.get_progress(job.job_id).render_progress is None
