"""Lightweight SQLite-backed background job worker for FastAPI (Milestone 9)."""

from __future__ import annotations

import asyncio
import uuid
import logging

from backend.orchestration.pipeline import VideoOrchestrationService
from backend.models.video_job import GenerationError, JobStatus
from backend.orchestration.errors import record_job_failure

logger = logging.getLogger(__name__)


class VideoJobWorker:
    """Manages bounded asynchronous execution of persisted video generation jobs."""

    def __init__(self, service: VideoOrchestrationService, *, max_concurrency: int = 1) -> None:
        self.service = service
        self.worker_id = f"worker_{uuid.uuid4().hex[:8]}"
        self._sem = asyncio.Semaphore(max(1, max_concurrency))
        self._tasks: dict[str, asyncio.Task] = {}

    def recover_interrupted(self) -> int:
        """Pause jobs that were left in 'running' state after a process restart."""
        return self.service.database.mark_interrupted_jobs_paused()

    @property
    def busy(self) -> bool:
        return any(not task.done() for task in self._tasks.values())

    def recover_queued(self) -> int:
        """Rehydrate persisted queued jobs after a restart."""
        ids = self.service.database.list_queued_video_job_ids()
        count = 0
        for job_id in ids:
            job = self.service.database.get_video_job(job_id)
            if job and (self.service.settings.llm_provider != 'router'
                        or job.credential_mode != ('byok' if self.service.settings.byok_active else 'server')
                        or job.video_type != 'overview' or job.character_style != 'stickman'
                        or (job.generation_fingerprint or '').startswith('revision:')):
                job.status = JobStatus.PAUSED
                job.locked_by = None
                legacy = job.video_type != 'overview' or job.character_style != 'stickman' or (job.generation_fingerprint or '').startswith('revision:')
                job.error = GenerationError(
                    stage=job.current_stage.value if job.current_stage else "repository_ingestion",
                    error_type="LegacyJob" if legacy else "ProviderConfiguration",
                    message="This job uses a retired workflow." if legacy else "Restore this job's original provider credentials.",
                    hint="Create a new overview video." if legacy else "Open Settings and restore the original API key mode, then resume.",
                    retryable=not legacy,
                )
                self.service.database.save_video_job(job)
                continue
            self.submit(job_id)
            count += 1
        return count

    async def shutdown(self) -> None:
        """Cancel worker tasks; keep unfinished jobs recoverable on next startup."""
        tasks = list(self._tasks.values())
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks,return_exceptions=True)
        self._tasks.clear()
        self.service.database.mark_interrupted_jobs_paused()

    def submit(self, job_id: str) -> None:
        job=self.service.database.get_video_job(job_id)
        if job is None or job.status not in {JobStatus.QUEUED,JobStatus.PAUSED,JobStatus.FAILED}:
            return
        if job_id in self._tasks and not self._tasks[job_id].done():
            return

        async def _runner() -> None:
            async with self._sem:
                try:
                    await self.service.run_job(job_id, worker_id=self.worker_id)
                except Exception as exc:
                    # The pipeline normally records errors. Catch setup failures too,
                    # but never overwrite another worker's job or a completed result.
                    try:
                        job = self.service.database.get_video_job(job_id)
                        if job and job.status in {JobStatus.QUEUED, JobStatus.RUNNING} and job.locked_by in {None, self.worker_id}:
                            record_job_failure(self.service.database, job, exc)
                            self.service.database.release_video_job_lock(job_id, self.worker_id)
                    except Exception as storage_error:
                        logger.error("Could not persist failure for job %s: %s. Restart to recover.", job_id, type(storage_error).__name__)
                finally:
                    self._tasks.pop(job_id, None)

        self._tasks[job_id] = asyncio.create_task(_runner())

    def cancel(self, job_id: str) -> bool:
        self.service.request_cancel(job_id)
        task = self._tasks.get(job_id)
        if task is not None and not task.done():
            task.cancel()
            return True
        return False
