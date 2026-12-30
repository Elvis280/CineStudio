"""Offline regression tests for actionable, resumable failures."""
import asyncio
from dataclasses import replace
import json

import httpx
import pytest

from backend.audio.provider import TTSProviderError
from backend.ingestion.github_client import GitHubNotFoundError
from backend.intelligence.provider import LLMProviderError
from backend.intelligence.retry_policy import ErrorCategory
from backend.main import create_app
from backend.models.video_job import GenerationError, JobStatus, StageName, StageStatus, VideoGenerationRequest
from backend.orchestration.errors import describe_failure
from backend.orchestration.pipeline import VideoOrchestrationService
from backend.orchestration.worker import VideoJobWorker
from backend.storage.database import RepositoryDatabase
from tests.test_video_orchestration import FakeRouter, _settings


@pytest.mark.parametrize("exc, code, retryable", [
    (GitHubNotFoundError("secret raw repository response"), "RepositoryNotFound", False),
    (LLMProviderError("secret raw response", category=ErrorCategory.RATE_LIMIT), "RateLimitPaused", True),
    (LLMProviderError("secret raw response", category=ErrorCategory.AUTH), "ProviderConfiguration", True),
    (LLMProviderError("secret raw response", category=ErrorCategory.VALIDATION), "ProviderOutputInvalid", True),
    (LLMProviderError("secret raw response", category=ErrorCategory.BUDGET_EXHAUSTED), "BudgetExhausted", True),
    (LLMProviderError("secret raw response", category=ErrorCategory.TRANSIENT, status_code=503), "ProviderUnavailable", True),
    (TTSProviderError("secret raw response", category="missing_configuration"), "AudioConfiguration", True),
    (TTSProviderError("secret raw response", category="quota_exhausted"), "RateLimitPaused", True),
    (TTSProviderError("secret raw response", category="alignment_failed"), "AudioAlignmentFailure", True),
    (TTSProviderError("secret raw response", category="provider_error"), "AudioProviderUnavailable", True),
    (TTSProviderError("secret raw response", category="invalid_audio"), "AudioResponseInvalid", True),
    (TimeoutError("secret raw response"), "TimedOut", True),
])
def test_error_categories_do_not_expose_provider_responses(exc, code, retryable):
    error = describe_failure("chapter_generation", exc)
    assert error.error_type == code and error.retryable is retryable
    assert error.hint and "secret raw" not in error.model_dump_json()


@pytest.mark.asyncio
async def test_corrupt_usage_ledger_releases_lock_and_preserves_checkpoints(tmp_path):
    settings = _settings(tmp_path)
    db = RepositoryDatabase(settings.database_path)
    db.initialize()
    svc = VideoOrchestrationService(settings, db, jobs_root=tmp_path / "jobs", llm_router=FakeRouter())
    job = svc.create_job(VideoGenerationRequest(repository_url="https://github.com/pallets/flask"))
    job.current_stage = StageName.REPOSITORY_INGESTION
    db.save_video_job(job)
    stages = db.get_job_stages(job.job_id)
    stages[0].status = StageStatus.COMPLETED
    db.save_job_stage(stages[0])
    ledger = tmp_path / "jobs" / job.job_id / "storyboard" / "usage_ledger.json"
    ledger.parent.mkdir(parents=True, exist_ok=True)
    ledger.write_text("not valid JSON", encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        await svc.run_job(job.job_id)
    failed = db.get_video_job(job.job_id)
    assert failed.status == JobStatus.FAILED and failed.locked_by is None
    assert failed.error.error_type == "InvalidCheckpoint" and not failed.error.retryable
    assert db.get_job_stages(job.job_id)[0].status == StageStatus.COMPLETED
    assert ledger.read_text() == "not valid JSON"  # never reset quota accounting


@pytest.mark.asyncio
async def test_worker_records_early_setup_failure(tmp_path, monkeypatch):
    settings = _settings(tmp_path)
    db = RepositoryDatabase(settings.database_path)
    db.initialize()
    svc = VideoOrchestrationService(settings, db, jobs_root=tmp_path / "jobs")
    job = svc.create_job(VideoGenerationRequest(repository_url="https://github.com/pallets/flask"))
    async def fail(*args, **kwargs):
        raise RuntimeError("private diagnostics")
    monkeypatch.setattr(svc, "run_job", fail)
    worker = VideoJobWorker(svc)
    worker.submit(job.job_id)
    await asyncio.gather(*worker._tasks.values())
    result = db.get_video_job(job.job_id)
    assert result.status == JobStatus.FAILED and result.error.hint
    assert "private diagnostics" not in result.model_dump_json()
    assert not worker.busy


@pytest.mark.asyncio
async def test_error_contract_and_resume_api(tmp_path, monkeypatch):
    settings = replace(_settings(tmp_path), llm_provider="router",
                       groq_api_key="test-only-key", gemini_api_key=None)
    app = create_app(settings=settings)
    db = app.state.database
    db.initialize()
    svc = app.state.video_orchestration
    svc.jobs_root = tmp_path / "jobs"
    job = svc.create_job(VideoGenerationRequest(repository_url="https://github.com/pallets/flask"))
    job.status = JobStatus.FAILED
    job.error = GenerationError(stage="educational_planning", error_type="LLMProviderError",
                                message="json_validate_failed: private provider data", retryable=True)
    db.save_video_job(job)
    submitted = []
    monkeypatch.setattr(app.state.video_worker, "submit", submitted.append)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
                                 base_url="http://test") as client:
        progress = await client.get(f"/api/videos/jobs/{job.job_id}/progress")
        assert progress.status_code == 200
        assert progress.json()["error"]["error_type"] == "ProviderOutputInvalid"
        assert "private provider data" not in progress.text
        resumed = await client.post(f"/api/videos/jobs/{job.job_id}/resume")
        assert resumed.status_code == 200 and submitted == [job.job_id]
        job.status = JobStatus.PAUSED
        job.error = GenerationError(stage="chapter_generation", error_type="BudgetExhausted", message="Old budget", hint="Start a new job", retryable=False)
        db.save_video_job(job)
        budget_resume = await client.post(f"/api/videos/jobs/{job.job_id}/resume")
        assert budget_resume.status_code == 200 and submitted == [job.job_id, job.job_id]
        job.status = JobStatus.FAILED
        job.error = describe_failure("repository_ingestion", GitHubNotFoundError("private"))
        db.save_video_job(job)
        rejected = await client.post(f"/api/videos/jobs/{job.job_id}/resume")
        assert rejected.status_code == 409 and "public" in rejected.json()["detail"]
        bad_input = await client.post("/api/videos/jobs", json={"repository_url": {"secret": "DO_NOT_ECHO"}})
        assert bad_input.status_code == 422 and "DO_NOT_ECHO" not in bad_input.text
        def broken(*args, **kwargs):
            raise RuntimeError("private storage error")
        monkeypatch.setattr(db, "list_video_jobs", broken)
        failure = await client.get("/api/videos/jobs")
        assert failure.status_code == 500
        assert "private storage error" not in failure.text
        assert "try again" in failure.json()["detail"]
        assert (await client.get("/health")).status_code == 200


@pytest.mark.parametrize("stage, code", [
    ("repository_intelligence", "ArchitectureFailure"),
    ("evidence_retrieval", "EvidenceFailure"),
    ("chapter_generation", "StoryboardFailure"),
    ("audio_synthesis", "AudioProcessingFailure"),
    ("timeline_compilation", "TimelineFailure"),
    ("composition_generation", "RenderFailure"),
    ("hyperframes_rendering", "RenderFailure"),
    ("final_verification", "MediaVerificationFailure"),
])
def test_each_pipeline_runtime_failure_has_a_stage_specific_safe_error(stage, code):
    error=describe_failure(stage, RuntimeError("secret.provider.raw"))
    assert error.error_type==code and error.retryable
    assert error.hint and "secret.provider.raw" not in error.model_dump_json()


def test_failed_final_media_verification_invalidates_only_render(tmp_path):
    from backend.orchestration.errors import record_job_failure
    settings=_settings(tmp_path)
    db=RepositoryDatabase(settings.database_path)
    db.initialize()
    job=VideoOrchestrationService(settings,db,jobs_root=tmp_path/"jobs").create_job(VideoGenerationRequest(repository_url="https://github.com/pallets/flask"))
    for stage in db.get_job_stages(job.job_id):
        stage.status=StageStatus.COMPLETED if stage.stage != StageName.FINAL_VERIFICATION else StageStatus.RUNNING
        db.save_job_stage(stage)
    job.status=JobStatus.RUNNING
    job.current_stage=StageName.FINAL_VERIFICATION
    db.save_video_job(job)
    record_job_failure(db,job,RuntimeError("invalid video"))
    records={s.stage:s for s in db.get_job_stages(job.job_id)}
    assert records[StageName.HYPERFRAMES_RENDERING].status==StageStatus.PENDING
    assert records[StageName.AUDIO_SYNTHESIS].status==StageStatus.COMPLETED
    assert records[StageName.FINAL_VERIFICATION].status==StageStatus.FAILED
    assert db.get_video_job(job.job_id).error.retryable
