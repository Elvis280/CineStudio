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
