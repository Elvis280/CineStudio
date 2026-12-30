"""RepoSketch CLI — runs the same production VideoOrchestrationService as the FastAPI API."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from backend.config import get_settings
from backend.models.video_job import JobStatus, VideoGenerationRequest
from backend.models.narration import GEMINI_ACHIRD_VOICE, DEFAULT_HINGLISH_VOICE
from backend.orchestration.pipeline import VideoOrchestrationService
from backend.storage.database import RepositoryDatabase


async def _cmd_generate_video(args: argparse.Namespace) -> int:
    settings = get_settings()
    db = RepositoryDatabase(settings.database_path)
    db.initialize()

    svc = VideoOrchestrationService(
        settings,
        db,
        jobs_root=args.output_dir,
        on_progress=lambda msg: print(msg, flush=True),
    )

    if args.resume:
        job_id = args.resume
        print(f"Resuming job: {job_id}", flush=True)
    else:
        if not args.repo:
            print("ERROR: --repo is required unless --resume is supplied.")
            return 2
        req = VideoGenerationRequest(
            repository_url=args.repo,
            narration_language=args.narration_language,
            voice=args.voice or ((GEMINI_ACHIRD_VOICE if settings.gemini_api_key and settings.gemini_tts_free_tier else DEFAULT_HINGLISH_VOICE)
                                 if args.narration_language == "hinglish" else "en-US-ChristopherNeural"),
            force_refresh=args.force_refresh,
        )
        job = svc.create_job(req)
        job_id = job.job_id
        print(f"Created job: {job_id} -> {job.output_dir}", flush=True)

    result = await svc.run_job(job_id, worker_id="cli")
    if result.status == JobStatus.PAUSED and result.error and result.error.error_type == "DiagramRequired":
        print(f"Generate the diagram at https://gitdiagram.com/{result.owner}/{result.repo}")
        print(f"Then run: python -m backend.cli generate-video --resume {result.job_id}")
        return 2
    manifest_path = Path(result.output_dir) / "manifest.json"
    print(f"\nJOB {result.job_id} FINISHED: status={result.status.value}")
    if manifest_path.exists():
        m = json.loads(manifest_path.read_text(encoding="utf-8"))
        print(f"  MP4:      {Path(result.output_dir) / 'video' / 'final.mp4'}")
        print(f"  Duration: {m.get('video_duration_seconds')}s | Size: {m.get('video_size_bytes')} bytes")
        print(f"  Chapters: {m.get('chapter_count')} | Words: {m.get('narration_word_count')} | Wall: {m.get('pipeline_wall_seconds')}s")
        print(f"  Manifest: {manifest_path}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="backend.cli", description="RepoSketch production video CLI")
    sub = parser.add_subparsers(dest="command", required=True)
    gv = sub.add_parser("generate-video", help="Generate a complete educational MP4 from a GitHub URL")
    gv.add_argument("--repo", type=str, default=None, help="Public GitHub repository URL")
    gv.add_argument("--narration-language", choices=["english","hinglish"], default="english")
    gv.add_argument("--voice", type=str, default=None, help="Voice identifier, e.g. gemini-Achird for Hinglish")
    gv.add_argument("--output-dir", type=str, default="outputs/jobs")
    gv.add_argument("--resume", type=str, default=None, help="Resume an existing job ID")
    gv.add_argument("--force-refresh", action="store_true")
    args = parser.parse_args()
    if args.command == "generate-video":
        return asyncio.run(_cmd_generate_video(args))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
