"""Tests for SQLite persistence and idempotent cache reuse."""

from pathlib import Path

from backend.models.repository import (
    EvidenceClassification,
    IndexingStatus,
    RepositoryFile,
    RepositoryIdentity,
    RepositoryMetadata,
    RepositoryProfile,
    Technology,
)
from backend.storage.database import RepositoryDatabase


def _sample_profile(commit_sha: str, description: str = "Demo repo") -> RepositoryProfile:
    identity = RepositoryIdentity(
        owner="pallets",
        repo="flask",
        canonical_url="https://github.com/pallets/flask",
    )
    metadata = RepositoryMetadata(
        identity=identity,
        description=description,
        default_branch="main",
        commit_sha=commit_sha,
        homepage_url="https://flask.palletsprojects.com",
        primary_language="Python",
    )
    return RepositoryProfile(
        identity=identity,
        commit_sha=commit_sha,
        status=IndexingStatus.COMPLETE,
        description=description,
        metadata=metadata,
        readme="# Flask",
        readme_path="README.md",
        files=[
            RepositoryFile(
                path="pyproject.toml",
                size=1024,
                sha="f1",
                extension=".toml",
                included=True,
                is_manifest=True,
                content_downloaded=True,
            ),
            RepositoryFile(
                path="node_modules/x/index.js",
                size=12,
                sha="f2",
                extension=".js",
                included=False,
                exclusion_reason="excluded_directory:node_modules",
            ),
        ],
        technologies=[
            Technology(
                name="Python",
                category="runtime",
                version=">=3.9",
                source_file="pyproject.toml",
                evidence="project.requires-python = '>=3.9'",
                confidence=0.95,
                evidence_classification=EvidenceClassification.CONFIGURED_INFRASTRUCTURE,
            )
        ],
        languages={"Python": 100_000},
        deployment_urls=["https://flask.palletsprojects.com"],
        total_files_discovered=2,
        files_included=1,
        files_excluded=1,
        files_downloaded=1,
        bytes_downloaded=1024,
    )


def test_save_retrieve_and_idempotent_upsert(tmp_path: Path) -> None:
    db = RepositoryDatabase(tmp_path / "reposketch.db")
    db.initialize()

    profile_v1 = _sample_profile("sha111")
    db.save_profile(profile_v1)
    db.save_profile(profile_v1)  # Idempotent repeat save

    cached = db.get_profile_by_commit("PALLETS", "FLASK", "sha111")
    assert cached is not None
    assert cached.from_cache is True
    assert cached.commit_sha == "sha111"
    assert len(cached.files) == 2
    assert len(cached.technologies) == 1

    latest = db.get_latest_profile("pallets", "flask")
    assert latest is not None
    assert latest.commit_sha == "sha111"

    techs = db.get_technologies("pallets", "flask")
    assert techs is not None
    assert len(techs) == 1
    assert techs[0].name == "Python"
    assert techs[0].version == ">=3.9"

    # Save a newer commit version
    profile_v2 = _sample_profile("sha222", description="Updated description")
    db.save_profile(profile_v2)

    assert db.get_profile_by_commit("pallets", "flask", "sha111") is not None
    latest_v2 = db.get_latest_profile("pallets", "flask")
    assert latest_v2 is not None
    assert latest_v2.commit_sha == "sha222"
    assert latest_v2.description == "Updated description"

    assert db.get_latest_profile("unknown", "repo") is None
    assert db.get_technologies("unknown", "repo") is None


def test_sqlite_persists_only_finished_videos(tmp_path: Path) -> None:
    import sqlite3
    from backend.models.video_job import JobStatus, VideoGenerationJob, VideoGenerationRequest

    db_path = tmp_path / "minimal.db"
    db1 = RepositoryDatabase(db_path)
    db1.initialize()

    # Profile remains session-only; queued job uses file checkpoints.
    db1.save_profile(_sample_profile("sha999"))
    queued_job = VideoGenerationJob(
        job_id="job_queued_1",
        repository_url="https://github.com/pallets/flask",
        owner="pallets",
        repo="flask",
        commit_sha="sha999",
        status=JobStatus.QUEUED,
        output_dir=str(tmp_path / "out_queued"),
        request=VideoGenerationRequest(repository_url="https://github.com/pallets/flask"),
    )
    db1.save_video_job(queued_job)

    # Finished video job (must persist to SQLite)
    out_done = tmp_path / "out_done"
    (out_done / "video").mkdir(parents=True)
    (out_done / "video" / "final.mp4").write_bytes(b"fake-mp4")
    done_job = VideoGenerationJob(
        job_id="job_done_1",
        repository_url="https://github.com/pallets/flask",
        owner="pallets",
        repo="flask",
        commit_sha="sha999",
        status=JobStatus.COMPLETED,
        output_dir=str(out_done),
        request=VideoGenerationRequest(repository_url="https://github.com/pallets/flask"),
    )
    db1.save_video_job(done_job)

    # Simulate restart with a fresh RepositoryDatabase instance
    db2 = RepositoryDatabase(db_path)
    db2.initialize()
    assert db2.get_latest_profile("pallets", "flask") is None
    assert db2.get_video_job("job_queued_1").status == JobStatus.QUEUED
    reloaded = db2.get_video_job("job_done_1")
    assert reloaded is not None
    assert reloaded.commit_sha == "sha999"
    assert reloaded.status == JobStatus.COMPLETED

    # Verify only the single generated_videos table exists
    conn = sqlite3.connect(str(db_path))
    tables = [
        r[0]
        for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    ]
    conn.close()
    assert tables == ["generated_videos"]



def test_active_checkpoint_recovery_lock_and_finished_cleanup(tmp_path: Path) -> None:
    import sqlite3
    from backend.models.video_job import JobStatus, VideoGenerationJob, VideoGenerationRequest, StageExecutionResult, StageName, StageStatus
    db_path = tmp_path / "jobs.db"
    jobs_root = tmp_path / "jobs"
    job_dir = jobs_root / "job_recover"
    job = VideoGenerationJob(job_id="job_recover", repository_url="https://github.com/pallets/flask",
                             owner="pallets", repo="flask", output_dir=str(job_dir),
                             request=VideoGenerationRequest(repository_url="https://github.com/pallets/flask"))
    db1 = RepositoryDatabase(db_path)
    db1.initialize()
    db1.save_video_job(job)
    assert db1.claim_video_job(job.job_id, "first")
    db1.save_job_stage(StageExecutionResult(job_id=job.job_id, stage=StageName.REPOSITORY_INGESTION,
                                            status=StageStatus.COMPLETED))
    db1.save_job_stage(StageExecutionResult(job_id=job.job_id, stage=StageName.CHAPTER_GENERATION,
                                            status=StageStatus.RUNNING))
    db2 = RepositoryDatabase(db_path)
    db2.initialize()
    assert db2.mark_interrupted_jobs_paused() == 1
    assert db2.get_video_job(job.job_id).locked_by is None
    assert db2.get_video_job(job.job_id).status == JobStatus.PAUSED
    stages = {x.stage: x.status for x in db2.get_job_stages(job.job_id)}
    assert stages[StageName.REPOSITORY_INGESTION] == StageStatus.COMPLETED
    assert stages[StageName.CHAPTER_GENERATION] == StageStatus.PENDING
    assert db2.requeue_video_job(job.job_id)
    assert db2.claim_video_job(job.job_id, "second")
    (job_dir / "video").mkdir(parents=True)
    video = job_dir / "video" / "final.mp4"
    video.write_bytes(b"fixture")
    finished = db2.get_video_job(job.job_id)
    finished.status = JobStatus.COMPLETED
    db2.save_video_job(finished)
    db2.release_video_job_lock(job.job_id, "second")
    with sqlite3.connect(db_path) as conn:
        import json
        row = conn.execute("SELECT job_json FROM generated_videos").fetchone()
        assert json.loads(row[0])["locked_by"] is None
    db3 = RepositoryDatabase(db_path)
    db3.initialize()
    assert db3.get_video_job(job.job_id).locked_by is None
    assert db3.get_job_stages(job.job_id)
    assert db3.list_video_jobs()[0].job_id == job.job_id
    video.unlink()
    assert not db3.list_video_jobs(jobs_root=jobs_root)
    assert db3.get_video_job(job.job_id) is None
    assert not job_dir.exists()


def test_bounded_repository_and_semantic_cache(tmp_path: Path, monkeypatch) -> None:
    import backend.storage.database as storage
    monkeypatch.setattr(storage, "_MAX_VERSIONS", 2)
    monkeypatch.setattr(storage, "_MAX_SEMANTIC", 2)
    db = RepositoryDatabase(tmp_path / "limited.db"); db.initialize()
    for i in range(3):
        db.save_profile(_sample_profile(f"sha{i}"))
        db.save_semantic_parse(f"key{i}", "pallets/flask", f"sha{i}", {"i": i})
    assert db.get_latest_profile("pallets", "flask").commit_sha == "sha2"
    assert db.get_profile_by_commit("pallets", "flask", "sha0") is None
    assert db.get_semantic_parse("key0") is None
    assert db.get_semantic_parse("key2") == {"i": 2}
