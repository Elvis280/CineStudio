"""Milestone 11 tests: component deep-dive validation, bounded context, cache fingerprint & API."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from backend.config import Settings
from backend.main import create_app
from backend.models.architecture import (
    ArchitectureArtifact,
    ArchitectureComponent,
    ArchitectureConnection,
    ArchitectureProviderStatus,
    SourceReference,
    VersionVerificationStatus,
)
from backend.models.repository import IndexingStatus, RepositoryIdentity, RepositoryMetadata, RepositoryProfile
from backend.models.video_job import JobStatus, VideoGenerationRequest
from backend.orchestration.component_context import build_component_context, compute_generation_fingerprint
from backend.orchestration.pipeline import VideoOrchestrationService
from backend.storage.database import RepositoryDatabase


def _seed_flask_with_arch(db: RepositoryDatabase) -> RepositoryIdentity:
    ident = RepositoryIdentity(owner="pallets", repo="flask", canonical_url="https://github.com/pallets/flask")
    db.save_profile(RepositoryProfile(
        identity=ident,
        commit_sha="49943b5a9441",
        status=IndexingStatus.COMPLETE,
        description="Lightweight Python WSGI web framework.",
        metadata=RepositoryMetadata(identity=ident, default_branch="main", commit_sha="49943b5a9441"),
    ))
    arch = ArchitectureArtifact(
        artifact_id="arch:test:flask",
        identity=ident,
        requested_commit_sha="49943b5a9441",
        provider_name="gitdiagram_mcp",
        provider_status=ArchitectureProviderStatus.AVAILABLE,
        version_status=VersionVerificationStatus.UNKNOWN,
        mermaid_source="flowchart TD\nnode_app[Flask app] --> node_ctx[Request context]\n",
        components=[
            ArchitectureComponent(
                id="comp:flask_application",
                name="Flask application",
                group="Application and routing",
                source_references=[SourceReference(path="src/flask/app.py", validated=True, match_type="exact_file")],
            ),
            ArchitectureComponent(
                id="comp:request_context",
                name="Request context",
                group="Request processing",
                source_references=[SourceReference(path="src/flask/ctx.py", validated=True, match_type="exact_file")],
            ),
        ],
        connections=[
            ArchitectureConnection(
                id="c1",
                source_component_id="comp:flask_application",
                target_component_id="comp:request_context",
                label="pushes context",
                relationship_type="communicates_with",
            )
        ],
    )
    db.save_architecture(arch)
    return ident


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        github_token=None,
        database_path=tmp_path / "m11.db",
        max_index_files=100,
        max_file_size_bytes=10_000,
        max_total_download_bytes=100_000,
        gitdiagram_provider="disabled",
    )


def test_component_context_validation_and_fingerprint(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    db = RepositoryDatabase(settings.database_path)
    db.initialize()
    _seed_flask_with_arch(db)
    arch = db.get_latest_architecture("pallets", "flask", "49943b5a9441")

    ctx = build_component_context(arch, "comp:request_context")
    assert ctx.name == "Request context"
    assert ctx.validated_source_paths == ["src/flask/ctx.py"]
    assert len(ctx.incoming_connections) == 1
    assert ctx.incoming_connections[0]["from_id"] == "comp:flask_application"
    assert ctx.architecture_version_status == "unknown"

    with pytest.raises(ValueError, match="does not belong"):
        build_component_context(arch, "comp:nonexistent")

    fp1 = compute_generation_fingerprint(
        owner="pallets", repo="flask", commit_sha="49943b5a9441",
        video_type="component_deep_dive", component_id="comp:request_context",
        character_style="stickman", voice="v1", strict_quality=False,
    )
    fp2 = compute_generation_fingerprint(
        owner="pallets", repo="flask", commit_sha="different_sha",
        video_type="component_deep_dive", component_id="comp:request_context",
        character_style="stickman", voice="v1", strict_quality=False,
    )
    assert fp1 != fp2


def test_deep_dive_job_validation_and_duplicate_reuse(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    db = RepositoryDatabase(settings.database_path)
    db.initialize()
    _seed_flask_with_arch(db)
    svc = VideoOrchestrationService(settings, db, jobs_root=tmp_path / "jobs", skip_render=True)

    with pytest.raises(ValueError, match="component_id is required"):
        svc.create_job(VideoGenerationRequest(repository_url="https://github.com/pallets/flask", video_type="component_deep_dive"))

    with pytest.raises(ValueError, match="not found in architecture"):
        svc.create_job(VideoGenerationRequest(
            repository_url="https://github.com/pallets/flask",
            video_type="component_deep_dive",
            component_id="comp:fake_node",
        ))

    j1 = svc.create_job(VideoGenerationRequest(
        repository_url="https://github.com/pallets/flask",
        video_type="component_deep_dive",
        component_id="comp:request_context",
    ))
    assert j1.component_name == "Request context"

    # Simulate completed MP4 and verify duplicate reuse
    mp4 = Path(j1.output_dir) / "video" / "final.mp4"
    mp4.parent.mkdir(parents=True, exist_ok=True)
    mp4.write_bytes(b"MP4")
    j1.status = JobStatus.COMPLETED
    db.save_video_job(j1)

    j2 = svc.create_job(VideoGenerationRequest(
        repository_url="https://github.com/pallets/flask",
        video_type="component_deep_dive",
        component_id="comp:request_context",
    ))
    assert j2.job_id == j1.job_id


@pytest.mark.asyncio
async def test_component_deep_dive_api_endpoints(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    app = create_app(settings=settings)
    db: RepositoryDatabase = app.state.database
    db.initialize()
    _seed_flask_with_arch(db)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r_comps = await client.get("/api/videos/repositories/pallets/flask/components")
        assert r_comps.status_code == 200
        assert len(r_comps.json()["components"]) == 2
        assert r_comps.json()["architecture_version_status"] == "unknown"

        r_ctx = await client.get("/api/videos/repositories/pallets/flask/components/comp:request_context/context")
        assert r_ctx.status_code == 200
        assert r_ctx.json()["name"] == "Request context"

        r_bad = await client.get("/api/videos/repositories/pallets/flask/components/comp:missing/context")
        assert r_bad.status_code == 404

        r_vids = await client.get("/api/videos/repositories/pallets/flask/videos")
        assert r_vids.status_code == 200
        assert "overviews" in r_vids.json() and "deep_dives" in r_vids.json()
