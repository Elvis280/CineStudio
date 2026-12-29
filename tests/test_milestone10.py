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
            "scenes": [{"scene_id": "ch1_s1", "template": "mascot_intro", "narration": [{"text": "Hello [ev:doc:readme] world."}]}],
        }],
    }), encoding="utf-8")
    (jdir / "timeline" / "timeline.json").write_text(json.dumps({
        "scenes": [{"scene_id": "ch1_s1", "video_start_seconds": 0.0, "duration_seconds": 12.5}]
    }), encoding="utf-8")
    (jdir / "manifest.json").write_text(json.dumps({"video_duration_seconds": 12.5, "artifacts": []}), encoding="utf-8")

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # 206 Partial Content byte-range request
        r_part = await client.get(f"/api/videos/jobs/{job.job_id}/video", headers={"Range": "bytes=10-29"})
        assert r_part.status_code == 206
        assert r_part.headers["content-range"] == "bytes 10-29/200"
        assert r_part.headers["accept-ranges"] == "bytes"
        assert r_part.content == mp4_bytes[10:30]

        # 416 Invalid range
        r_bad = await client.get(f"/api/videos/jobs/{job.job_id}/video", headers={"Range": "bytes=500-600"})
        assert r_bad.status_code == 416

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
        assert det["chapters"][0]["narration"] == ["Hello world."]
        assert "ev:doc:readme" not in det["summary"]
        # Structured evidence_ids preserved!
        assert det["chapters"][0]["evidence_ids"] == ["ev:doc:readme"]

        # Thumbnail returns PNG
        r_thumb = await client.get(f"/api/videos/jobs/{job.job_id}/thumbnail")
        assert r_thumb.status_code == 200
        assert r_thumb.headers["content-type"] == "image/png"
