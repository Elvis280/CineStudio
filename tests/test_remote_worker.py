"""Tests for the multi-service internal worker and RemoteVideoJobWorker adapter."""

from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest

from backend.models.video_job import JobStatus, VideoGenerationJob, VideoGenerationRequest
from backend.orchestration.pipeline import VideoOrchestrationService
from backend.orchestration.remote_worker import RemoteVideoJobWorker
from backend.storage.database import RepositoryDatabase
from backend.worker_app import create_worker_app
from tests.test_video_orchestration import _settings


@pytest.mark.asyncio
async def test_worker_app_rejects_bad_internal_token(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "worker.db"))
    monkeypatch.setenv("REPOSKETCH_INTERNAL_TOKEN", "internal-secret-token")
    worker_app = create_worker_app()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=worker_app), base_url="http://worker") as client:
        assert (await client.get("/health")).status_code == 200
        assert (await client.get("/jobs/job_missing/status")).status_code == 401
        assert (await client.post("/jobs/job_missing/cancel")).status_code == 401
        resp = await client.get("/jobs/job_missing/status", headers={"X-Internal-Token": "internal-secret-token"})
        assert resp.status_code == 404


@pytest.mark.asyncio
async def test_remote_worker_dispatches_and_mirrors_completion(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "worker.db"))
    monkeypatch.setenv("REPOSKETCH_INTERNAL_TOKEN", "secret-123")
    worker_app = create_worker_app()

    settings = _settings(tmp_path)
    api_db = RepositoryDatabase(tmp_path / "api.db")
    api_db.initialize()
    svc = VideoOrchestrationService(settings, api_db, jobs_root=tmp_path / "jobs")

    job = VideoGenerationJob(
        job_id="job_remote_1",
        repository_url="https://github.com/pallets/flask",
        owner="pallets",
        repo="flask",
        status=JobStatus.QUEUED,
        output_dir=str(tmp_path / "jobs" / "job_remote_1"),
        request=VideoGenerationRequest(repository_url="https://github.com/pallets/flask"),
    )
    api_db.save_video_job(job)

    async def fake_run_job(self: VideoOrchestrationService, job_id: str, worker_id: str = "w") -> VideoGenerationJob:
        cur = self.database.get_video_job(job_id)
        assert cur is not None
        cur.status = JobStatus.COMPLETED
        self.database.save_video_job(cur)
        return cur

    remote = RemoteVideoJobWorker(
        svc,
        worker_url="http://worker",
        internal_token="secret-123",
        transport=httpx.ASGITransport(app=worker_app),
        poll_interval_seconds=0.1,
    )

    with patch.object(VideoOrchestrationService, "run_job", new=fake_run_job):
        remote.submit(job.job_id)
        task = remote._tasks[job.job_id]
        await asyncio.wait_for(task, timeout=5.0)

    mirrored = api_db.get_video_job(job.job_id)
    assert mirrored is not None
    assert mirrored.status == JobStatus.COMPLETED
    assert not remote.busy
