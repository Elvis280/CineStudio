"""RepoSketch CLI — runs the same production VideoOrchestrationService as the FastAPI API."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from backend.config import get_settings
from backend.models.video_job import VideoGenerationRequest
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
            video_type=args.video_type,
            component_id=args.component_id,
            parent_job_id=args.parent_job_id,
            character_style=args.character_style,
            voice=args.voice,
            strict_quality=args.strict_quality,
            force_refresh=args.force_refresh,
        )
        job = svc.create_job(req)
        job_id = job.job_id
        print(f"Created job: {job_id} -> {job.output_dir}", flush=True)

    result = await svc.run_job(job_id, worker_id="cli")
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
    gv.add_argument("--video-type", type=str, default="overview", choices=["overview", "component_deep_dive"])
    gv.add_argument("--component-id", type=str, default=None, help="Architecture component ID for deep dive")
    gv.add_argument("--parent-job-id", type=str, default=None, help="Optional parent overview job ID")
    gv.add_argument("--character-style", type=str, default="stickman", choices=["stickman", "detailed_mascot"])
    gv.add_argument("--voice", type=str, default="en-US-ChristopherNeural")
    gv.add_argument("--output-dir", type=str, default="outputs/jobs")
    gv.add_argument("--resume", type=str, default=None, help="Resume an existing job ID")
    gv.add_argument("--strict-quality", action="store_true")
    gv.add_argument("--force-refresh", action="store_true")
    args = parser.parse_args()
    if args.command == "generate-video":
        return asyncio.run(_cmd_generate_video(args))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
