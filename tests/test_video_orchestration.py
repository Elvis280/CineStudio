"""Automated tests for Milestone 9: End-to-End Video Orchestration, Locking, Checkpoints, API & CLI."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import httpx
import pytest

from backend.audio.provider import AudioProvider, SynthesisResult
from backend.config import Settings
from backend.main import create_app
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

    async def route_structured(self, *, task_type, chapter_id, system_prompt, user_payload, response_model, usage_tracker):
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

    router = FakeRouter()
    svc = VideoOrchestrationService(
        settings, db, jobs_root=tmp_path / "jobs",
        audio_provider=FakeTTS(), llm_router=router, skip_render=True,
    )
    job = svc.create_job(VideoGenerationRequest(repository_url="https://github.com/pallets/flask"))

    with (
        patch("backend.orchestration.pipeline.probe_audio_duration", return_value=3.0),
        patch("backend.orchestration.pipeline.subprocess.run"),
        patch("backend.orchestration.pipeline.build_composition_with_node", return_value={"scene_count": 2}),
    ):
        done = await svc.run_job(job.job_id, worker_id="w1")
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

        r_404 = await client.get("/api/videos/jobs/nonexistent")
        assert r_404.status_code == 404

        r_list = await client.get("/api/videos/jobs")
        assert r_list.status_code == 200
        assert isinstance(r_list.json(), list)
