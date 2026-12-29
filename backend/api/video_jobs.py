"""FastAPI endpoints for Milestone 9 & 10: Video Generation Jobs, Range Streaming & Learning Artifacts."""

from __future__ import annotations

import json
import re
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import FileResponse, Response, StreamingResponse

from backend.audio.narration_cleaner import strip_inline_evidence_markers
from backend.models.video_job import (
    VideoGenerationJob,
    VideoGenerationProgress,
    VideoGenerationRequest,
)
from backend.orchestration.component_context import build_component_context
from backend.orchestration.pipeline import VideoOrchestrationService
from backend.orchestration.worker import VideoJobWorker
from backend.storage.database import RepositoryDatabase

router = APIRouter(prefix="/api/videos/jobs", tags=["video-jobs"])
repo_videos_router = APIRouter(prefix="/api/videos/repositories", tags=["video-jobs"])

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
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _public_job(job: VideoGenerationJob) -> dict:
    """Return job dict without exposing private absolute filesystem locations."""
    d = job.model_dump(mode="json")
    d["output_dir"] = ""
    return d


@router.post("", status_code=status.HTTP_202_ACCEPTED)
async def create_video_job(payload: VideoGenerationRequest, request: Request) -> dict:
    try:
        job = _orch(request).create_job(payload)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    _worker(request).submit(job.job_id)
    return _public_job(job)


@router.get("")
async def list_video_jobs(request: Request) -> list[dict]:
    jobs = _db(request).list_video_jobs()
    out = []
    for job in jobs:
        d = _public_job(job)
        manifest = _load_json_if_exists(_safe_job_file(job, "manifest.json"))
        if manifest:
            d["title"] = manifest.get("title") or f"{job.owner}/{job.repo} Overview"
            d["video_duration_seconds"] = manifest.get("video_duration_seconds", 0.0)
            d["video_size_bytes"] = manifest.get("video_size_bytes", 0)
            d["chapter_count"] = manifest.get("chapter_count", 0)
            d["narration_word_count"] = manifest.get("narration_word_count", 0)
            d["has_thumbnail"] = _safe_job_file(job, "previews/ch1_s1.png").exists()
            d["has_video"] = _safe_job_file(job, "video/final.mp4").exists()
            d["quality_warnings_count"] = manifest.get("quality_summary", {}).get("warning_count", 0)
        sb = _load_json_if_exists(_safe_job_file(job, "storyboard/storyboard.json"))
        if sb and sb.get("title"):
            d["title"] = sb["title"]
        out.append(d)
    return out


@router.get("/{job_id}")
async def get_video_job(job_id: str, request: Request) -> dict:
    job = _db(request).get_video_job(job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Job '{job_id}' not found.")
    return _public_job(job)


@router.get("/{job_id}/progress", response_model=VideoGenerationProgress)
async def get_job_progress(job_id: str, request: Request) -> VideoGenerationProgress:
    prog = _orch(request).get_progress(job_id)
    if prog is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Job '{job_id}' not found.")
    return prog


@router.post("/{job_id}/cancel")
async def cancel_video_job(job_id: str, request: Request) -> dict:
    job = _db(request).get_video_job(job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Job '{job_id}' not found.")
    _worker(request).cancel(job_id)
    return _public_job(_db(request).get_video_job(job_id))


@router.post("/{job_id}/resume")
async def resume_video_job(job_id: str, request: Request) -> dict:
    job = _db(request).get_video_job(job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Job '{job_id}' not found.")
    _worker(request).submit(job_id)
    return _public_job(job)


@router.get("/{job_id}/artifacts")
async def list_job_artifacts(job_id: str, request: Request) -> dict:
    job = _db(request).get_video_job(job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Job '{job_id}' not found.")
    data = _load_json_if_exists(_safe_job_file(job, "manifest.json"))
    if not data:
        return {"job_id": job_id, "status": job.status.value, "artifacts": []}
    return {"job_id": job_id, "status": job.status.value, "artifacts": data.get("artifacts", [])}


@router.get("/{job_id}/details")
async def get_job_details(job_id: str, request: Request) -> dict:
    """Return full sanitized learning-page bundle (manifest, timeline, transcript, architecture, evidence, quality)."""
    job = _db(request).get_video_job(job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Job '{job_id}' not found.")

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
        first_scene = ch["scenes"][0] if ch.get("scenes") else None
        sid = first_scene["scene_id"] if first_scene else ""
        tl_scene = tl_by_scene.get(sid, {})
        raw_paragraphs = [seg.get("text", "") for seg in (first_scene or {}).get("narration", [])]
        clean_paragraphs = [strip_inline_evidence_markers(p) for p in raw_paragraphs if strip_inline_evidence_markers(p)]
        chapters.append({
            "chapter_id": ch["chapter_id"],
            "order": ch["order"],
            "title": ch["title"],
            "learning_objective": ch.get("learning_objective", ""),
            "template": (first_scene or {}).get("template", ""),
            "start_seconds": float(tl_scene.get("video_start_seconds", 0.0)),
            "duration_seconds": float(tl_scene.get("duration_seconds", 0.0)),
            "narration": clean_paragraphs,
            "evidence_ids": ch.get("required_evidence_ids", []),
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
        "has_video": _safe_job_file(job, "video/final.mp4").exists(),
    }


@router.get("/{job_id}/captions")
async def get_job_captions(job_id: str, request: Request) -> Response:
    job = _db(request).get_video_job(job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Job '{job_id}' not found.")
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
    job = _db(request).get_video_job(job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Job '{job_id}' not found.")
    previews_dir = _safe_job_file(job, "previews")
    preferred = previews_dir / "ch1_s1.png"
    if preferred.exists():
        return FileResponse(str(preferred), media_type="image/png")
    if previews_dir.exists():
        pngs = sorted(previews_dir.glob("*.png"))
        if pngs:
            return FileResponse(str(pngs[0]), media_type="image/png")
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Thumbnail not available.")


@router.get("/{job_id}/video")
async def get_job_video(job_id: str, request: Request):
    """Serve final.mp4 with HTTP byte-range (206 Partial Content) support for instant seeking."""
    job = _db(request).get_video_job(job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Job '{job_id}' not found.")
    video_path = _safe_job_file(job, "video/final.mp4")
    if not video_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Final MP4 not available for this job.")

    file_size = video_path.stat().st_size
    range_header = request.headers.get("range")
    base_headers = {
        "Accept-Ranges": "bytes",
        "Content-Disposition": f'inline; filename="{job.repo}_overview.mp4"',
    }

    if not range_header:
        return FileResponse(str(video_path), media_type="video/mp4", headers=base_headers)

    match = _RANGE_RE.match(range_header.strip())
    if not match:
        raise HTTPException(status_code=status.HTTP_416_REQUESTED_RANGE_NOT_SATISFIABLE, detail="Malformed Range header.")

    start_s, end_s = match.groups()
    start = int(start_s) if start_s else 0
    end = int(end_s) if end_s else file_size - 1
    if start >= file_size or start > end:
        return Response(
            status_code=status.HTTP_416_REQUESTED_RANGE_NOT_SATISFIABLE,
            headers={"Content-Range": f"bytes */{file_size}"},
        )
    end = min(end, file_size - 1)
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
    return StreamingResponse(_iter_file(), status_code=status.HTTP_206_PARTIAL_CONTENT, media_type="video/mp4", headers=headers)


# ------------------------------------------------------------------
# Milestone 11: Component Deep-Dive Discovery & Repository Grouping
# ------------------------------------------------------------------

@repo_videos_router.get("/{owner}/{repo}/videos")
async def list_repository_videos(owner: str, repo: str, request: Request) -> dict:
    db = _db(request)
    matching = [
        _public_job(j)
        for j in db.list_video_jobs(limit=100)
        if j.owner.lower() == owner.lower() and j.repo.lower() == repo.lower()
    ]
    overviews = [j for j in matching if j.get("video_type", "overview") == "overview"]
    deep_dives = [j for j in matching if j.get("video_type") == "component_deep_dive"]
    return {
        "owner": owner,
        "repo": repo,
        "overviews": overviews,
        "deep_dives": deep_dives,
    }


@repo_videos_router.get("/{owner}/{repo}/components")
async def list_repository_components(owner: str, repo: str, request: Request) -> dict:
    db = _db(request)
    profile = db.get_latest_profile(owner, repo)
    if profile is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Repository '{owner}/{repo}' not indexed.")
    arch = db.get_latest_architecture(owner, repo, profile.commit_sha)
    if arch is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"No architecture artifact for '{owner}/{repo}'.")

    jobs_for_repo = [
        j for j in db.list_video_jobs(limit=100)
        if j.owner.lower() == owner.lower()
        and j.repo.lower() == repo.lower()
        and j.video_type == "component_deep_dive"
    ]
    jobs_by_comp: dict[str, list[dict]] = {}
    for j in jobs_for_repo:
        if j.component_id:
            jobs_by_comp.setdefault(j.component_id, []).append(_public_job(j))

    comps = []
    for c in arch.components:
        comps.append({
            "id": c.id,
            "name": c.name,
            "group": c.group,
            "description": c.description,
            "source_references": [sr.model_dump() for sr in c.source_references],
            "deep_dive_jobs": jobs_by_comp.get(c.id, []),
        })
    return {
        "owner": owner,
        "repo": repo,
        "commit_sha": profile.commit_sha,
        "architecture_version_status": arch.version_status.value,
        "components": comps,
    }


@repo_videos_router.get("/{owner}/{repo}/components/{component_id}/context")
async def get_component_deep_dive_context(owner: str, repo: str, component_id: str, request: Request) -> dict:
    db = _db(request)
    profile = db.get_latest_profile(owner, repo)
    if profile is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Repository '{owner}/{repo}' not indexed.")
    arch = db.get_latest_architecture(owner, repo, profile.commit_sha)
    if arch is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"No architecture artifact for '{owner}/{repo}'.")
    kg = db.get_latest_knowledge_graph(owner, repo, profile.commit_sha)
    try:
        ctx = build_component_context(arch, component_id, kg)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    existing = [
        _public_job(j)
        for j in db.list_video_jobs(limit=100)
        if j.owner.lower() == owner.lower()
        and j.repo.lower() == repo.lower()
        and j.video_type == "component_deep_dive"
        and j.component_id == component_id
    ]
    return {
        **ctx.to_dict(),
        "commit_sha": profile.commit_sha,
        "deep_dive_jobs": existing,
    }
