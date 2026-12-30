"""Video job lifecycle, diagram review, and saved video artifacts."""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import FileResponse, Response, StreamingResponse

from backend.architecture.architecture_service import diagram_ready
from backend.architecture.provider import ArchitectureProviderError, ArchitectureRateLimitError
from backend.audio.narration_cleaner import strip_inline_evidence_markers
from backend.intelligence.provider_registry import ProviderRegistry
from backend.models.video_job import (
    JobStatus,
    VideoGenerationJob,
    VideoGenerationProgress,
    VideoGenerationRequest,
)
from backend.orchestration.errors import public_error
from backend.orchestration.pipeline import VideoOrchestrationService
from backend.orchestration.worker import VideoJobWorker
from backend.storage.database import RepositoryDatabase

router = APIRouter(prefix="/api/videos/jobs", tags=["video-jobs"])

_RANGE_RE = re.compile(r"bytes=(\d*)-(\d*)")
_CHUNK_SIZE = 1024 * 512  # 512 KB


def _db(request: Request) -> RepositoryDatabase:
    return request.app.state.database


def _orch(request: Request) -> VideoOrchestrationService:
    return request.app.state.video_orchestration


def _worker(request: Request) -> VideoJobWorker:
    return request.app.state.video_worker


def _safe_job_file(job: VideoGenerationJob, rel_path: str) -> Path:
    job_dir = Path(job.output_dir).resolve()
    target = (job_dir / rel_path).resolve()
    if job_dir not in target.parents:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid artifact path.")
    return target


def _load_json_if_exists(path: Path):
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError,ValueError):
        return None


def _public_job(job: VideoGenerationJob) -> dict:
    """Return job dict without exposing private absolute filesystem locations."""
    d = job.model_dump(mode="json")
    d["output_dir"] = ""
    safe_error = public_error(job.error) if job.status in {JobStatus.FAILED, JobStatus.PAUSED} else None
    d["error"] = safe_error.model_dump(mode="json") if safe_error else None
    return d


def _require_job(request:Request, job_id:str)->VideoGenerationJob:
    job=_db(request).get_video_job(job_id)
    if job is None:
        raise HTTPException(status_code=404,detail=f"Job '{job_id}' not found.")
    return job


def _thumbnail(job:VideoGenerationJob)->Path|None:
    previews=_safe_job_file(job,"previews")
    if not previews.is_dir():return None
    for name in ("intro_s1.png","ch1_s1.png"):
        candidate=_safe_job_file(job,f"previews/{name}")
        if candidate.is_file():return candidate
    for p in sorted(previews.glob("*.png")):
        candidate=_safe_job_file(job,f"previews/{p.name}")
        if candidate.is_file():return candidate
    return None


def _has_final_video(job: VideoGenerationJob) -> bool:
    if job.status not in {JobStatus.COMPLETED, JobStatus.COMPLETED_WITH_WARNINGS}:
        return False
    p = _safe_job_file(job, "video/final.mp4")
    try:
        return p.is_file() and p.stat().st_size > 0
    except OSError:
        return False


def _job_summary(job:VideoGenerationJob)->dict:
    result=_public_job(job)
    manifest=_load_json_if_exists(_safe_job_file(job,"manifest.json")) or {}
    storyboard=_load_json_if_exists(_safe_job_file(job,"storyboard/storyboard.json")) or {}
    result.update({
        "title":storyboard.get("title") or manifest.get("title") or f"{job.owner}/{job.repo} Overview",
        "video_duration_seconds":manifest.get("video_duration_seconds",0),
        "video_size_bytes":manifest.get("video_size_bytes",0),
        "chapter_count":manifest.get("chapter_count",0),
        "narration_word_count":manifest.get("narration_word_count",0),
        "has_thumbnail":_thumbnail(job) is not None,
        "has_video":_has_final_video(job),
        "quality_warnings_count":(manifest.get("quality_summary") or {}).get("warning_count",0),
    })
    return result


def _require_free_provider(request: Request, status_code: int) -> None:
    """Verify local provider configuration without making a network request."""
    settings = request.app.state.settings
    if settings.llm_provider == "router":
        registry = ProviderRegistry.from_settings(settings)
        if any(
            entry["available"] and registry.config.is_model_allowed_free(name, entry["model"])[0]
            for name, entry in registry.availability_snapshot().items()
        ):
            return
    raise HTTPException(status_code, "Configure a free Groq or Gemini API key in Settings before generating.")


@router.post("", status_code=status.HTTP_202_ACCEPTED)
async def create_video_job(payload: VideoGenerationRequest, request: Request) -> dict:
    _require_free_provider(request, 400)
    try:
        job = _orch(request).create_job(payload)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    if job.status in {JobStatus.QUEUED,JobStatus.PAUSED,JobStatus.FAILED}:
        _worker(request).submit(job.job_id)
    return _job_summary(job)


@router.get("")
async def list_video_jobs(request:Request,limit:int=100,offset:int=0)->list[dict]:
    if not 1<=limit<=500 or offset<0:
        raise HTTPException(status_code=422,detail="limit must be 1-500 and offset nonnegative.")
    return [_job_summary(job) for job in _db(request).list_video_jobs(limit=limit,offset=offset,jobs_root=_orch(request).jobs_root)]


@router.get("/{job_id}")
async def get_video_job(job_id: str, request: Request) -> dict:
    job = _require_job(request,job_id)
    return _job_summary(job)


@router.delete("/{job_id}")
async def delete_video_job(job_id: str, request: Request) -> dict:
    try:
        deleted = await asyncio.to_thread(_db(request).delete_video_job, job_id, _orch(request).jobs_root)
    except ValueError as exc:
        raise HTTPException(409, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(503, detail="Could not remove job files. Close any open video and retry.") from exc
    if not deleted:
        raise HTTPException(404, detail="Job not found.")
    return {"deleted": True}


@router.get("/{job_id}/progress", response_model=VideoGenerationProgress)
async def get_job_progress(job_id: str, request: Request) -> VideoGenerationProgress:
    prog = _orch(request).get_progress(job_id)
    if prog is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Job '{job_id}' not found.")
    return prog


@router.post("/{job_id}/cancel")
async def cancel_video_job(job_id: str, request: Request) -> dict:
    job = _require_job(request,job_id)
    if job.status in {JobStatus.COMPLETED,JobStatus.COMPLETED_WITH_WARNINGS}:
        raise HTTPException(status_code=409,detail="Completed videos cannot be cancelled.")
    _worker(request).cancel(job_id)
    return _public_job(_require_job(request,job_id))


@router.post("/{job_id}/diagram/check")
async def check_job_diagram(job_id: str, request: Request) -> dict:
    """One fresh MCP lookup. Browser polling remains bounded and cancellable."""
    job = _require_job(request, job_id)
    if job.status != JobStatus.PAUSED or not job.error or job.error.error_type != "DiagramRequired":
        raise HTTPException(409, "This job is not waiting for an architecture diagram.")
    if not job.commit_sha:
        raise HTTPException(409, "Repository indexing must finish before checking a diagram.")
    profile = _db(request).get_profile_by_commit(job.owner, job.repo, job.commit_sha)
    if profile is None:
        from backend.models.repository import RepositoryProfile
        saved = _load_json_if_exists(_safe_job_file(job, "repository/profile.json"))
        if saved:
            candidate = RepositoryProfile.model_validate(saved)
            if candidate.commit_sha == job.commit_sha and candidate.identity.owner.lower() == job.owner.lower() and candidate.identity.repo.lower() == job.repo.lower():
                profile = candidate
                _db(request).save_profile(profile)
    if not profile or profile.metadata.is_private:
        raise HTTPException(400, "GitDiagram checks require an indexed public repository.")
    try:
        artifact = await asyncio.wait_for(
            request.app.state.architecture_service.fetch_and_store(
                job.owner, job.repo, force_refresh=True, commit_sha=job.commit_sha
            ), timeout=15,
        )
    except ArchitectureRateLimitError:
        raise HTTPException(429, "GitDiagram is rate limiting requests. Wait and try again.")
    except (ArchitectureProviderError, TimeoutError):
        raise HTTPException(503, "GitDiagram is temporarily unavailable. Try again shortly.")
    return {"available": diagram_ready(artifact)}


@router.get("/{job_id}/diagram/preview")
async def get_diagram_preview(job_id: str, request: Request):
    job = _require_job(request, job_id)
    preview = _safe_job_file(job, "architecture/preview.svg")
    if not preview.is_file():
        raise HTTPException(404, "No rendered diagram preview is available.")
    return FileResponse(preview, media_type="image/svg+xml",
                        headers={"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox",
                                 "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"})


@router.post("/{job_id}/resume")
async def resume_video_job(job_id: str, request: Request) -> dict:
    job = _require_job(request,job_id)
    if job.status in {JobStatus.COMPLETED,JobStatus.COMPLETED_WITH_WARNINGS,JobStatus.CANCELLED}:
        raise HTTPException(status_code=409,detail=f"A {job.status.value} job cannot be resumed. Start a new overview instead.")
    if job.video_type != 'overview' or job.character_style != 'stickman' or (job.generation_fingerprint or '').startswith('revision:'):
        raise HTTPException(status_code=409,detail='Legacy videos remain viewable; create a new overview to render again.')
    if job.credential_mode != ('byok' if _orch(request).settings.byok_active else 'server'):
        raise HTTPException(status_code=409,detail='Restore the original API credential mode from Settings before resuming.')
    _require_free_provider(request, 409)
    try:
        _orch(request).validate_narration_voice(job.voice)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    waiting_for_diagram = job.status == JobStatus.PAUSED and job.error and job.error.error_type == "DiagramRequired"
    approving_diagram = job.status == JobStatus.PAUSED and job.error and job.error.error_type == "DiagramReady"
    if "without_diagram" in request.query_params:
        raise HTTPException(409, "GitDiagram is required. The local diagram option has been removed.")
    if waiting_for_diagram:
        artifact = _db(request).get_latest_architecture(job.owner, job.repo, job.commit_sha)
        if not diagram_ready(artifact):
            raise HTTPException(409, "Generate the diagram in GitDiagram and check again first.")
    if approving_diagram:
        from backend.models.architecture import ArchitectureArtifact
        saved = _load_json_if_exists(_safe_job_file(job, "architecture/architecture.json"))
        if not saved or not diagram_ready(ArchitectureArtifact.model_validate(saved)):
            raise HTTPException(409, "This preview is not from GitDiagram. Start a new job.")
        if not _safe_job_file(job, "architecture/preview.svg").is_file():
            raise HTTPException(409, "The diagram preview is missing. Start a new job.")
    if job.status in {JobStatus.PAUSED,JobStatus.FAILED}:
        safe_error = public_error(job.error)
        if safe_error is not None and not safe_error.retryable:
            raise HTTPException(status_code=409, detail=safe_error.hint or safe_error.message)
        if not _db(request).requeue_video_job(job_id,
                                             require_preview=bool(waiting_for_diagram), approve_diagram=bool(approving_diagram)):
            raise HTTPException(status_code=409, detail="This job is already being processed. Refresh its progress.")
    _worker(request).submit(job_id)
    return _public_job(_require_job(request,job_id))


@router.get("/{job_id}/artifacts")
async def list_job_artifacts(job_id: str, request: Request) -> dict:
    job = _require_job(request,job_id)
    data = _load_json_if_exists(_safe_job_file(job, "manifest.json"))
    if not data:
        return {"job_id": job_id, "status": job.status.value, "artifacts": []}
    return {"job_id": job_id, "status": job.status.value, "artifacts": data.get("artifacts", [])}


@router.get("/{job_id}/details")
async def get_job_details(job_id: str, request: Request) -> dict:
    """Return full sanitized learning-page bundle (manifest, timeline, transcript, architecture, evidence, quality)."""
    job = _require_job(request,job_id)

    manifest = _load_json_if_exists(_safe_job_file(job, "manifest.json")) or {}
    timeline = _load_json_if_exists(_safe_job_file(job, "timeline/timeline.json")) or {}
    storyboard = _load_json_if_exists(_safe_job_file(job, "storyboard/storyboard.json")) or {}
    quality = _load_json_if_exists(_safe_job_file(job, "storyboard/quality_report.json")) or {}
    usage = _load_json_if_exists(_safe_job_file(job, "storyboard/provider_usage.json")) or {}
    evidence = _load_json_if_exists(_safe_job_file(job, "evidence/evidence.json")) or {}
    architecture = _load_json_if_exists(_safe_job_file(job, "architecture/architecture.json"))

    # Build chapter list with REAL compiled timeline offsets & cleaned viewer-facing narration
    tl_by_scene = {s["scene_id"]: s for s in timeline.get("scenes", [])}
    chapters = []
    for ch in storyboard.get("chapters", []):
        scene_list=ch.get("scenes",[])
        if not scene_list: continue
        first_scene=scene_list[0]
        timed=[tl_by_scene[x["scene_id"]] for x in scene_list if x["scene_id"] in tl_by_scene]
        start_seconds=float(timed[0].get("video_start_seconds",0)) if timed else 0.0
        end_seconds=max((float(x.get("video_start_seconds",0))+float(x.get("duration_seconds",0)) for x in timed),default=start_seconds)
        paragraphs=[strip_inline_evidence_markers(seg.get("text","")) for sc in scene_list for seg in sc.get("narration",[])]
        chapters.append({
            "chapter_id":ch["chapter_id"],"order":ch["order"],"title":ch["title"],
            "learning_objective":ch.get("learning_objective",""),"template":first_scene.get("template",""),
            "start_seconds":start_seconds,"duration_seconds":round(end_seconds-start_seconds,3),
            "narration":[p for p in paragraphs if p],"evidence_ids":ch.get("required_evidence_ids",[]),
        })

    # Sanitize architecture payload (remove raw_artifact blobs if large)
    arch_public = None
    if architecture:
        arch_public = {
            "provider_name": architecture.get("provider_name"),
            "version_status": architecture.get("version_status", "unknown"),
            "mermaid_source": architecture.get("mermaid_source", ""),
            "explanation": architecture.get("explanation", ""),
            "components": [
                {
                    "id": c.get("id"),
                    "name": c.get("name"),
                    "group": c.get("group"),
                    "description": c.get("description", ""),
                    "source_references": c.get("source_references", []),
                }
                for c in architecture.get("components", [])
            ],
            "connections": architecture.get("connections", []),
        }

    return {
        "job": _public_job(job),
        "title": storyboard.get("title") or f"{job.owner}/{job.repo} Overview",
        "summary": strip_inline_evidence_markers(storyboard.get("summary", "")),
        "manifest": manifest,
        "chapters": chapters,
        "quality": quality,
        "provider_usage": usage,
        "evidence": evidence,
        "architecture": arch_public,
        "has_captions": _safe_job_file(job, "video/final.vtt").exists(),
        "has_video": _has_final_video(job),
    }


@router.get("/{job_id}/captions")
async def get_job_captions(job_id: str, request: Request) -> Response:
    job = _require_job(request,job_id)
    vtt_path = _safe_job_file(job, "video/final.vtt")
    if not vtt_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Captions not available.")
    raw = vtt_path.read_text(encoding="utf-8")
    # Strip any inline evidence markers from viewer-facing WebVTT
    cleaned_lines = [
        line if ("-->" in line or line.startswith("WEBVTT")) else strip_inline_evidence_markers(line)
        for line in raw.splitlines()
    ]
    return Response(content="\n".join(cleaned_lines) + "\n", media_type="text/vtt; charset=utf-8")


@router.get("/{job_id}/thumbnail")
async def get_job_thumbnail(job_id: str, request: Request) -> FileResponse:
    job = _require_job(request,job_id)
    thumbnail=_thumbnail(job)
    if thumbnail is None:raise HTTPException(status_code=404,detail="Thumbnail not available.")
    return FileResponse(str(thumbnail),media_type="image/png")


@router.get("/{job_id}/video")
@router.head("/{job_id}/video",include_in_schema=False)
async def get_job_video(job_id: str, request: Request):
    """Serve final.mp4 with HTTP byte-range (206 Partial Content) support for instant seeking."""
    job = _require_job(request,job_id)
    video_path = _safe_job_file(job, "video/final.mp4")
    if job.status not in {JobStatus.COMPLETED, JobStatus.COMPLETED_WITH_WARNINGS}:
        raise HTTPException(409, "Video generation is not complete. Check job progress.")
    if not _has_final_video(job):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Final MP4 is missing or empty. Generate a new video or restore the file.")

    try:
        file_size = video_path.stat().st_size
    except OSError:
        raise HTTPException(503, "Video file cannot be read. Check local storage and retry.") from None
    range_header = request.headers.get("range")
    base_headers = {
        "Accept-Ranges": "bytes",
        "Content-Disposition": f'inline; filename="{job.repo}_overview.mp4"',
    }

    if not range_header:
        return FileResponse(str(video_path), media_type="video/mp4", headers=base_headers)

    match=_RANGE_RE.fullmatch(range_header.strip())
    def unsatisfiable():
        return Response(status_code=416,headers={**base_headers,"Content-Range":f"bytes */{file_size}"})
    if not match or file_size<=0:return unsatisfiable()
    start_s,end_s=match.groups()
    if not start_s and not end_s:return unsatisfiable()
    if len(start_s)>20 or len(end_s)>20:return unsatisfiable()
    if not start_s:
        n=int(end_s)
        if n<=0:return unsatisfiable()
        start=max(0,file_size-n);end=file_size-1
    else:
        start=int(start_s);end=int(end_s) if end_s else file_size-1
    if start>=file_size or start>end:return unsatisfiable()
    end=min(end,file_size-1)
    content_length = end - start + 1

    def _iter_file():
        with open(video_path, "rb") as f:
            f.seek(start)
            remaining = content_length
            while remaining > 0:
                chunk = f.read(min(_CHUNK_SIZE, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
                yield chunk

    headers = {
        **base_headers,
        "Content-Range": f"bytes {start}-{end}/{file_size}",
        "Content-Length": str(content_length),
    }
    if request.method=="HEAD":
        return Response(status_code=206,media_type="video/mp4",headers=headers)
    return StreamingResponse(_iter_file(), status_code=206, media_type="video/mp4", headers=headers)
