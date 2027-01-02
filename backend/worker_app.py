"""Internal renderer/worker service for the multi-service RepoSketch architecture.

Runs ONLY on the private Docker network (no public port exposed). Reuses the exact
same VideoOrchestrationService and pipeline.py — zero duplicated rendering logic.
"""

from __future__ import annotations

import asyncio
import hmac
import logging
from dataclasses import replace
from typing import Any

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from backend.config import get_settings
from backend.models.architecture import ArchitectureArtifact
from backend.models.repository import RepositoryProfile
from backend.models.video_job import JobStatus, StageExecutionResult, VideoGenerationJob
from backend.orchestration.errors import record_job_failure
from backend.orchestration.pipeline import VideoOrchestrationService
from backend.storage.database import RepositoryDatabase

logger = logging.getLogger(__name__)


class WorkerCredentials(BaseModel):
    """Per-job credentials passed in memory over the private Docker network (never persisted)."""

    groq_api_key: str | None = Field(default=None, repr=False)
    gemini_api_key: str | None = Field(default=None, repr=False)
    github_token: str | None = Field(default=None, repr=False)
    byok_active: bool = False


class RunJobRequest(BaseModel):
    job: VideoGenerationJob
    stages: list[StageExecutionResult] = Field(default_factory=list)
    credentials: WorkerCredentials | None = None
    profile: RepositoryProfile | None = None
    architecture: ArchitectureArtifact | None = None


def create_worker_app() -> FastAPI:
    base_settings = get_settings()
    internal_token = base_settings.internal_token
    database = RepositoryDatabase(base_settings.database_path)
    database.initialize()

    app = FastAPI(title="RepoSketch Internal Worker", docs_url=None, redoc_url=None, openapi_url=None)
    tasks: dict[str, asyncio.Task[None]] = {}
    services: dict[str, VideoOrchestrationService] = {}
    sem = asyncio.Semaphore(1)

    def _check_auth(x_internal_token: str | None) -> None:
        if internal_token and not hmac.compare_digest(x_internal_token or "", internal_token):
            raise HTTPException(status_code=401, detail="Invalid internal worker token.")

    @app.get("/health")
    async def health() -> dict[str, Any]:
        busy = any(not t.done() for t in tasks.values())
        return {"status": "ok", "busy": busy, "active_jobs": [j for j, t in tasks.items() if not t.done()]}

    @app.post("/jobs/run")
    async def run_job(
        payload: RunJobRequest,
        x_internal_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        _check_auth(x_internal_token)
        job_id = payload.job.job_id
        existing = tasks.get(job_id)
        if existing is not None and not existing.done():
            return {"accepted": True, "already_running": True, "job_id": job_id}

        # Seed the worker's in-memory session store with the job & existing stage checkpoints.
        job_copy = payload.job.model_copy(deep=True)
        job_copy.status = JobStatus.QUEUED
        job_copy.locked_by = None
        database.save_video_job(job_copy)
        for st in payload.stages:
            database.save_job_stage(st)
        if payload.profile is not None:
            database.save_profile(payload.profile)
        if payload.architecture is not None:
            database.save_architecture(payload.architecture, make_active=True)

        effective_settings = base_settings
        if payload.credentials is not None:
            creds = payload.credentials
            effective_github = creds.github_token if creds.github_token is not None else base_settings.github_token
            if creds.byok_active:
                effective_settings = replace(
                    base_settings,
                    byok_active=True,
                    groq_api_key=creds.groq_api_key,
                    gemini_api_key=creds.gemini_api_key,
                    github_token=effective_github,
                    llm_provider="router",
                    llm_api_key=None,
                    llm_model=None,
                    llm_base_url=None,
                    gemini_tts_free_tier=bool(creds.gemini_api_key),
                    free_tier_confirmed=True,
                )
            else:
                effective_settings = replace(
                    base_settings,
                    groq_api_key=creds.groq_api_key or base_settings.groq_api_key,
                    gemini_api_key=creds.gemini_api_key or base_settings.gemini_api_key,
                    github_token=effective_github,
                )

        svc = VideoOrchestrationService(effective_settings, database)
        services[job_id] = svc

        async def _runner() -> None:
            async with sem:
                try:
                    await svc.run_job(job_id, worker_id="remote_worker")
                except Exception as exc:
                    logger.error("Worker job %s failed: %s", job_id, type(exc).__name__)
                    cur = database.get_video_job(job_id)
                    if cur and cur.status in {JobStatus.QUEUED, JobStatus.RUNNING}:
                        record_job_failure(database, cur, exc)
                        database.release_video_job_lock(job_id, "remote_worker")
                finally:
                    tasks.pop(job_id, None)
                    services.pop(job_id, None)

        tasks[job_id] = asyncio.create_task(_runner())
        return {"accepted": True, "already_running": False, "job_id": job_id}

    @app.post("/jobs/{job_id}/cancel")
    async def cancel_job(
        job_id: str,
        x_internal_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        _check_auth(x_internal_token)
        svc = services.get(job_id)
        if svc is not None:
            svc.request_cancel(job_id)
        task = tasks.get(job_id)
        if task is not None and not task.done():
            task.cancel()
            return {"cancelled": True, "job_id": job_id}
        return {"cancelled": False, "job_id": job_id}

    @app.get("/jobs/{job_id}/status")
    async def job_status(
        job_id: str,
        x_internal_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        _check_auth(x_internal_token)
        job = database.get_video_job(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Job not found on worker.")
        stages = database.get_job_stages(job_id)
        running = job_id in tasks and not tasks[job_id].done()
        return {
            "job": job.model_dump(mode="json"),
            "stages": [s.model_dump(mode="json") for s in stages],
            "running": running,
        }

    return app


app = create_worker_app()
