"""Milestone 10 tests: narration sanitation, safe summary truncation, HTTP byte-range video & learning API."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from backend.audio.narration_cleaner import strip_inline_evidence_markers, truncate_summary_safely
from backend.config import Settings
from backend.main import create_app
from backend.models.video_job import JobStatus, VideoGenerationRequest
from backend.orchestration.pipeline import VideoOrchestrationService
from backend.storage.database import RepositoryDatabase


def test_strip_inline_evidence_markers_preserves_sentences() -> None:
    raw = "Flask is lightweight [ev:doc:readme], and delegates routing via ev:src:app:wsgi_app. Also uses (ev:declared:pyproject)!"
    clean = strip_inline_evidence_markers(raw)
    assert "ev:" not in clean
    assert "Flask is lightweight" in clean
    assert "[" not in clean and "]" not in clean

    raw2 = "As noted in ev:doc:readme, Flask stays small."
    assert "ev:" not in strip_inline_evidence_markers(raw2)


def test_truncate_summary_safely_never_cuts_words() -> None:
    text = "When you are kicking off a brand-new web project, picking the right foundation matters. Flask keeps things nimble and focused."
    out = truncate_summary_safely(text, max_chars=96)
    assert out.endswith("matters.") or out.endswith("…")
    assert not out.endswith(" F")


@pytest.mark.asyncio
async def test_video_byte_range_streaming_details_and_captions(tmp_path: Path) -> None:
    settings = Settings(
        github_token=None,
        database_path=tmp_path / "m10.db",
        max_index_files=100,
        max_file_size_bytes=10_000,
        max_total_download_bytes=100_000,
        gitdiagram_provider="disabled",
    )
    app = create_app(settings=settings)
    db: RepositoryDatabase = app.state.database
    db.initialize()
    svc = VideoOrchestrationService(settings, db, jobs_root=tmp_path / "jobs", skip_render=True)
    job = svc.create_job(VideoGenerationRequest(repository_url="https://github.com/pallets/flask"))
    job.owner = "pallets"
    job.repo = "flask"
    job.commit_sha = "49943b5a9441"
    job.status = JobStatus.COMPLETED_WITH_WARNINGS
    db.save_video_job(job)

    jdir = Path(job.output_dir)
    (jdir / "video").mkdir(parents=True, exist_ok=True)
    (jdir / "storyboard").mkdir(parents=True, exist_ok=True)
    (jdir / "timeline").mkdir(parents=True, exist_ok=True)
    (jdir / "previews").mkdir(parents=True, exist_ok=True)

    mp4_bytes = b"0123456789" * 20  # 200 bytes
    (jdir / "video" / "final.mp4").write_bytes(mp4_bytes)
    (jdir / "video" / "final.vtt").write_text("WEBVTT\n\n00:00:00.000 --> 00:00:02.000\nHello [ev:doc:readme] Flask!\n", encoding="utf-8")
    (jdir / "previews" / "ch1_s1.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 32)
    (jdir / "storyboard" / "storyboard.json").write_text(json.dumps({
        "title": "Flask Test",
        "summary": "Summary [ev:doc:readme]",
        "chapters": [{
            "chapter_id": "ch1", "order": 1, "title": "Intro", "learning_objective": "Why Flask",
            "required_evidence_ids": ["ev:doc:readme"],
            "scenes": [{"scene_id": "ch1_s1", "template": "mascot_intro", "narration": [{"text": "Hello [ev:doc:readme] world."}]},{"scene_id":"ch1_s2","template":"diagram_focus","narration":[{"text":"Second component."}]}],
        }],
    }), encoding="utf-8")
    (jdir / "timeline" / "timeline.json").write_text(json.dumps({
        "scenes": [{"scene_id": "ch1_s1", "video_start_seconds": 0.0, "duration_seconds": 12.5},{"scene_id":"ch1_s2","video_start_seconds":12.5,"duration_seconds":8.0}]
    }), encoding="utf-8")
    (jdir / "manifest.json").write_text(json.dumps({"video_duration_seconds": 12.5, "artifacts": []}), encoding="utf-8")

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # An unfinished render must not be served even if a partial MP4 exists.
        job.status=JobStatus.RUNNING
        db.save_video_job(job)
        not_ready=await client.get(f"/api/videos/jobs/{job.job_id}/video")
        assert not_ready.status_code==409
        job.status=JobStatus.COMPLETED_WITH_WARNINGS
        db.save_video_job(job)
        # 206 Partial Content byte-range request
        r_part = await client.get(f"/api/videos/jobs/{job.job_id}/video", headers={"Range": "bytes=10-29"})
        assert r_part.status_code == 206
        assert r_part.headers["content-range"] == "bytes 10-29/200"
        assert r_part.headers["accept-ranges"] == "bytes"
        assert r_part.content == mp4_bytes[10:30]

        # 416 Invalid range
        r_bad = await client.get(f"/api/videos/jobs/{job.job_id}/video", headers={"Range": "bytes=500-600"})
        assert r_bad.status_code == 416
        for range_value,expected in [("bytes=-10",mp4_bytes[-10:]),("bytes=190-",mp4_bytes[190:])]:
            tail=await client.get(f"/api/videos/jobs/{job.job_id}/video",headers={"Range":range_value})
            assert tail.status_code==206 and tail.content==expected
        for bad in ["bytes=-","bytes=0-10garbage","bytes=-0","bytes=1-2,5-7","bytes=0-"+"9"*100]:
            rejected=await client.get(f"/api/videos/jobs/{job.job_id}/video",headers={"Range":bad})
            assert rejected.status_code==416 and rejected.headers["content-range"]=="bytes */200"
        head=await client.head(f"/api/videos/jobs/{job.job_id}/video",headers={"Range":"bytes=-10"})
        assert head.status_code==206 and head.headers["content-length"]=="10" and not head.content
        for action in ["resume","cancel"]:
            assert (await client.post(f"/api/videos/jobs/{job.job_id}/{action}")).status_code==409

        # Captions strip inline evidence IDs
        r_cap = await client.get(f"/api/videos/jobs/{job.job_id}/captions")
        assert r_cap.status_code == 200
        assert "ev:doc:readme" not in r_cap.text
        assert "Hello Flask!" in r_cap.text

        # Details sanitize private output_dir and strip inline evidence markers
        r_det = await client.get(f"/api/videos/jobs/{job.job_id}/details")
        assert r_det.status_code == 200
        det = r_det.json()
        assert det["job"]["output_dir"] == ""
        assert det["chapters"][0]["narration"] == ["Hello world.","Second component."]
        assert det["chapters"][0]["duration_seconds"]==20.5
        assert "ev:doc:readme" not in det["summary"]
        # Structured evidence_ids preserved!
        assert det["chapters"][0]["evidence_ids"] == ["ev:doc:readme"]

        # Thumbnail returns PNG
        r_thumb = await client.get(f"/api/videos/jobs/{job.job_id}/thumbnail")
        assert r_thumb.status_code == 200
        assert r_thumb.headers["content-type"] == "image/png"
        listed=(await client.get("/api/videos/jobs")).json()
        assert listed[0]["has_thumbnail"] and listed[0]["has_video"]
        assert (await client.get("/api/videos/repositories/pallets/flask/videos")).status_code==404
        assert (await client.get("/api/system/narration-options")).json()["languages"][1]["id"]=="hinglish"
        assert (await client.get("/api/videos/jobs?limit=-1")).status_code==422


@pytest.mark.asyncio
async def test_delete_job_api_only_removes_idle_owned_job(tmp_path: Path) -> None:
    settings = Settings(github_token=None, database_path=tmp_path / "delete.db", max_index_files=100,
                        max_file_size_bytes=10000, max_total_download_bytes=100000, gitdiagram_provider="disabled")
    app = create_app(settings=settings)
    db = app.state.database; db.initialize()
    svc = VideoOrchestrationService(settings, db, jobs_root=tmp_path / "jobs", skip_render=True)
    app.state.video_orchestration = svc
    job = svc.create_job(VideoGenerationRequest(repository_url="https://github.com/pallets/flask"))
    root = Path(job.output_dir)
    (root / "video").mkdir(parents=True)
    (root / "video" / "final.mp4").write_bytes(b"fixture")
    keep = root.parent / "keep.txt"; keep.write_text("keep")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.delete(f"/api/videos/jobs/{job.job_id}")).status_code == 409
        job.status = JobStatus.COMPLETED
        db.save_video_job(job)
        result = await client.delete(f"/api/videos/jobs/{job.job_id}")
        assert result.status_code == 200 and result.json()["deleted"]
        assert (await client.get("/api/videos/jobs")).json() == []
        assert (await client.get(f"/api/videos/jobs/{job.job_id}")).status_code == 404
    assert not root.exists() and keep.exists()
