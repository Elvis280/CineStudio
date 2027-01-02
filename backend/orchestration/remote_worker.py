"""Remote worker client mirroring the VideoJobWorker interface for multi-service mode.

Used ONLY when REPOSKETCH_WORKER_URL is configured (e.g., Docker Compose hybrid split).
Local development and tests continue using embedded VideoJobWorker unchanged.
"""

from __future__ import annotations

import asyncio
import logging

import httpx

from backend.models.video_job import JobStatus, StageExecutionResult, VideoGenerationJob
from backend.orchestration.errors import record_job_failure
from backend.orchestration.pipeline import VideoOrchestrationService

logger = logging.getLogger(__name__)

_TERMINAL_STATUSES = {
    JobStatus.COMPLETED,
    JobStatus.COMPLETED_WITH_WARNINGS,
    JobStatus.FAILED,
    JobStatus.PAUSED,
    JobStatus.CANCELLED,
}


class RemoteVideoJobWorker:
    """Dispatches jobs over internal HTTP to backend.worker_app and mirrors progress."""

    def __init__(
        self,
        service: VideoOrchestrationService,
        *,
        worker_url: str,
        internal_token: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        poll_interval_seconds: float = 1.5,
    ) -> None:
        self.service = service
        self._worker_url = worker_url.rstrip("/")
        self._headers = {"X-Internal-Token": internal_token} if internal_token else {}
        self._transport = transport
        self._poll_interval = max(0.1, poll_interval_seconds)
        self._tasks: dict[str, asyncio.Task[None]] = {}

    def recover_interrupted(self) -> int:
        return self.service.database.mark_interrupted_jobs_paused()

    @property
    def busy(self) -> bool:
        return any(not task.done() for task in self._tasks.values())

    def recover_queued(self) -> int:
        ids = self.service.database.list_queued_video_job_ids()
        for job_id in ids:
            self.submit(job_id)
        return len(ids)

    async def shutdown(self) -> None:
        tasks = list(self._tasks.values())
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._tasks.clear()
        self.service.database.mark_interrupted_jobs_paused()

    def submit(self, job_id: str) -> None:
        job = self.service.database.get_video_job(job_id)
        if job is None or job.status not in {JobStatus.QUEUED, JobStatus.PAUSED, JobStatus.FAILED}:
            return
        if job_id in self._tasks and not self._tasks[job_id].done():
            return

        async def _dispatch_and_poll() -> None:
            try:
                cur_job = self.service.database.get_video_job(job_id)
                if cur_job is None:
                    return
                stages = self.service.database.get_job_stages(job_id)
                profile = (
                    self.service.database.get_profile_by_commit(cur_job.owner, cur_job.repo, cur_job.commit_sha)
                    if cur_job.commit_sha
                    else self.service.database.get_latest_profile(cur_job.owner, cur_job.repo)
                )
                architecture = self.service.database.get_latest_architecture(
                    cur_job.owner, cur_job.repo, cur_job.commit_sha
                )
                settings = self.service.settings
                payload = {
                    "job": cur_job.model_dump(mode="json"),
                    "stages": [s.model_dump(mode="json") for s in stages],
                    "credentials": {
                        "groq_api_key": settings.groq_api_key,
                        "gemini_api_key": settings.gemini_api_key,
                        "github_token": settings.github_token,
                        "byok_active": settings.byok_active,
                    },
                    "profile": profile.model_dump(mode="json") if profile is not None else None,
                    "architecture": architecture.model_dump(mode="json") if architecture is not None else None,
                }
                async with httpx.AsyncClient(
                    base_url=self._worker_url,
                    headers=self._headers,
                    timeout=httpx.Timeout(20.0),
                    transport=self._transport,
                ) as client:
                    resp = await client.post("/jobs/run", json=payload)
                    resp.raise_for_status()

                    while True:
                        await asyncio.sleep(self._poll_interval)
                        st_resp = await client.get(f"/jobs/{job_id}/status")
                        if st_resp.status_code == 404:
                            continue
                        st_resp.raise_for_status()
                        data = st_resp.json()
                        remote_job = VideoGenerationJob.model_validate(data["job"])
                        self.service.database.save_video_job(remote_job)
                        for raw_stage in data.get("stages", []):
                            self.service.database.save_job_stage(StageExecutionResult.model_validate(raw_stage))
                        if not data.get("running") and remote_job.status in _TERMINAL_STATUSES:
                            break
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.error("Remote worker dispatch failed for %s: %s", job_id, type(exc).__name__)
                cur = self.service.database.get_video_job(job_id)
                if cur and cur.status in {JobStatus.QUEUED, JobStatus.RUNNING}:
                    record_job_failure(self.service.database, cur, exc)
            finally:
                self._tasks.pop(job_id, None)

        self._tasks[job_id] = asyncio.create_task(_dispatch_and_poll())

    def cancel(self, job_id: str) -> bool:
        self.service.request_cancel(job_id)
        task = self._tasks.get(job_id)
        had_task = task is not None and not task.done()
        if had_task:
            task.cancel()

        async def _send_cancel() -> None:
            try:
                async with httpx.AsyncClient(
                    base_url=self._worker_url,
                    headers=self._headers,
                    timeout=httpx.Timeout(10.0),
                    transport=self._transport,
                ) as client:
                    await client.post(f"/jobs/{job_id}/cancel")
            except Exception as exc:
                logger.warning("Could not notify remote worker to cancel %s: %s", job_id, type(exc).__name__)

        try:
            asyncio.get_running_loop().create_task(_send_cancel())
        except RuntimeError:
            pass
        return had_task
