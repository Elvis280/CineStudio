"""Lightweight SQLite-backed background job worker for FastAPI (Milestone 9)."""

from __future__ import annotations

import asyncio
import uuid

from backend.orchestration.pipeline import VideoOrchestrationService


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

    def submit(self, job_id: str) -> None:
        if job_id in self._tasks and not self._tasks[job_id].done():
            return

        async def _runner() -> None:
            async with self._sem:
                try:
                    await self.service.run_job(job_id, worker_id=self.worker_id)
                except Exception:
                    # Error details are already persisted on the job & stage records
                    pass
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
