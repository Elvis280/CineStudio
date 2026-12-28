"""Tests for KnowledgeGraphBuilder, queries, SQLite migration, and technology context."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from backend.analysis.technology_detector import TechnologyDetector
from backend.config import Settings
from backend.graph.builder import KnowledgeGraphBuilder
from backend.graph.queries import get_component_detail, get_component_subgraph, list_components
from backend.graph.validator import validate_knowledge_graph
from backend.models.architecture import (
    ArchitectureArtifact,
    ArchitectureComponent,
    ArchitectureConnection,
    ArchitectureProviderStatus,
    SourceReference,
    VersionVerificationStatus,
)
from backend.models.knowledge_graph import GraphEvidenceClassification, NodeType
from backend.models.repository import (
    EvidenceClassification,
    RepositoryFile,
    RepositoryIdentity,
    RepositoryMetadata,
    RepositoryProfile,
    Technology,
    TechnologyContext,
)
from backend.storage.database import RepositoryDatabase


def _make_settings(tmp_path: Path, **overrides) -> Settings:
    defaults = dict(
        github_token=None,
        database_path=tmp_path / "kg.db",
        max_index_files=1000,
        max_file_size_bytes=262_144,
        max_total_download_bytes=1_048_576,
        max_graph_nodes=500,
        max_graph_edges=1000,
        max_subgraph_depth=2,
    )
    defaults.update(overrides)
    return Settings(**defaults)


def _sample_profile() -> RepositoryProfile:
    identity = RepositoryIdentity(
        owner="pallets",
        repo="flask",
        canonical_url="https://github.com/pallets/flask",
    )
    return RepositoryProfile(
        identity=identity,
        commit_sha="sha-abc",
        metadata=RepositoryMetadata(
            identity=identity,
            default_branch="main",
            commit_sha="sha-abc",
            primary_language="Python",
        ),
        files=[
            RepositoryFile(path="pyproject.toml", size=120, sha="m1", is_manifest=True),
            RepositoryFile(path="src/flask/app.py", size=240, sha="f1", is_entrypoint=True),
            RepositoryFile(path="src/flask/ctx.py", size=180, sha="f2"),
        ],
        technologies=[
            Technology(
                name="Flask",
                category="framework",
                version=">=3.0",
                source_file="pyproject.toml",
                evidence="Declared and imported",
                confidence=0.98,
                evidence_classification=EvidenceClassification.CONFIRMED_USAGE,
                context=TechnologyContext.CORE_RUNTIME,
            )
        ],
    )


def _sample_arch(identity: RepositoryIdentity) -> ArchitectureArtifact:
    return ArchitectureArtifact(
        artifact_id="arch:gitdiagram_mcp:pallets/flask:sha-abc:1",
        identity=identity,
        requested_commit_sha="sha-abc",
        provider_name="gitdiagram_mcp",
        provider_status=ArchitectureProviderStatus.AVAILABLE,
        version_status=VersionVerificationStatus.UNKNOWN,
        components=[
            ArchitectureComponent(
                id="comp:flask_app",
                name="Flask App",
                group="Core",
                source_references=[
                    SourceReference(path="src/flask/app.py", validated=True, match_type="exact_file"),
                    SourceReference(path="src/missing.py", validated=False, match_type="unverified"),
                ],
            ),
            ArchitectureComponent(
                id="comp:context",
                name="Context",
                group="Core",
                source_references=[
                    SourceReference(path="src/flask/ctx.py", validated=True, match_type="exact_file"),
                ],
            ),
        ],
        connections=[
            ArchitectureConnection(
                id="conn:1",
                source_component_id="comp:flask_app",
                target_component_id="comp:context",
                label="pushes context",
            )
        ],
    )


def test_graph_without_architecture_does_not_invent_components(tmp_path: Path) -> None:
    profile = _sample_profile()
    builder = KnowledgeGraphBuilder(_make_settings(tmp_path))
    kg = builder.build(profile, architecture=None)

    assert validate_knowledge_graph(kg) == []
    assert kg.coverage.architecture_available is False
    assert list_components(kg) == []
    assert any("no architecture components were invented" in lim.lower() for lim in kg.limitations)


def test_graph_stability_provenance_subgraph_and_persistence(tmp_path: Path) -> None:
    profile = _sample_profile()
    arch = _sample_arch(profile.identity)
    builder = KnowledgeGraphBuilder(_make_settings(tmp_path))

    kg1 = builder.build(profile, arch)
    kg2 = builder.build(profile, arch)

    # Stable deterministic IDs
    assert kg1.graph_id == kg2.graph_id
    assert [n.id for n in kg1.nodes] == [n.id for n in kg2.nodes]
    assert [e.id for e in kg1.edges] == [e.id for e in kg2.edges]
    assert validate_knowledge_graph(kg1) == []

    # Provenance keeps provider-inferred relationships separate from directly observed facts
    comp_node = next(n for n in kg1.nodes if n.id == "comp:flask_app")
    assert comp_node.evidence_classification == GraphEvidenceClassification.PROVIDER_INFERRED
    file_node = next(n for n in kg1.nodes if n.node_type == NodeType.FILE and n.properties["path"] == "src/flask/app.py")
    assert file_node.evidence_classification == GraphEvidenceClassification.DIRECTLY_OBSERVED

    detail = get_component_detail(kg1, "comp:flask_app")
    assert detail is not None
    assert "src/flask/app.py" in detail.source_files
    assert "src/missing.py" in detail.unverified_references
    assert "comp:context" in detail.connected_component_ids

    sub = get_component_subgraph(kg1, "comp:flask_app", depth=1, max_nodes=20)
    assert sub is not None
    sub_ids = {n.id for n in sub.nodes}
    assert "comp:flask_app" in sub_ids
    assert "comp:context" in sub_ids

    # Persist & reload (idempotent)
    db = RepositoryDatabase(tmp_path / "kg.db")
    db.initialize()
    db.save_profile(profile)
    db.save_architecture(arch)
    db.save_knowledge_graph(kg1)
    db.save_knowledge_graph(kg1)

    loaded = db.get_latest_knowledge_graph("pallets", "flask")
    assert loaded is not None
    assert loaded.graph_id == kg1.graph_id
    assert len(loaded.nodes) == len(kg1.nodes)
    assert len(loaded.edges) == len(kg1.edges)


def test_graph_size_limits_mark_truncated(tmp_path: Path) -> None:
    profile = _sample_profile()
    for i in range(25):
        profile.files.append(RepositoryFile(path=f"src/mod_{i}.py", size=50, sha=f"s{i}"))

    builder = KnowledgeGraphBuilder(_make_settings(tmp_path, max_graph_nodes=10, max_graph_edges=50))
    kg = builder.build(profile)
    assert kg.coverage.graph_truncated is True
    assert len(kg.nodes) <= 10


def test_non_destructive_migration_adds_context_column(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy.db"
    # Simulate a Milestone 1 database without the `context` column
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        CREATE TABLE repositories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            owner TEXT NOT NULL, repo TEXT NOT NULL,
            owner_lower TEXT NOT NULL, repo_lower TEXT NOT NULL,
            canonical_url TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            UNIQUE(owner_lower, repo_lower)
        );
        CREATE TABLE repository_versions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            repository_id INTEGER NOT NULL, commit_sha TEXT NOT NULL,
            status TEXT NOT NULL, description TEXT, default_branch TEXT NOT NULL,
            profile_json TEXT NOT NULL, tree_truncated INTEGER NOT NULL DEFAULT 0,
            total_files_discovered INTEGER NOT NULL DEFAULT 0,
            files_downloaded INTEGER NOT NULL DEFAULT 0, bytes_downloaded INTEGER NOT NULL DEFAULT 0,
            indexed_at TEXT NOT NULL, UNIQUE(repository_id, commit_sha)
        );
        CREATE TABLE technologies (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            version_id INTEGER NOT NULL, name TEXT NOT NULL, category TEXT NOT NULL,
            version TEXT, source_file TEXT NOT NULL, evidence TEXT NOT NULL,
            confidence REAL NOT NULL, evidence_classification TEXT NOT NULL
        );
        INSERT INTO repositories (owner, repo, owner_lower, repo_lower, canonical_url, created_at, updated_at)
        VALUES ('pallets', 'flask', 'pallets', 'flask', 'https://github.com/pallets/flask', '2026-01-01', '2026-01-01');
        INSERT INTO repository_versions (repository_id, commit_sha, status, default_branch, profile_json, indexed_at)
        VALUES (1, 'oldsha', 'complete', 'main', '{}', '2026-01-01');
        INSERT INTO technologies (version_id, name, category, version, source_file, evidence, confidence, evidence_classification)
        VALUES (1, 'Flask', 'framework', '3.0', 'pyproject.toml', 'declared', 0.9, 'declared_dependency');
        """
    )
    conn.close()

    db = RepositoryDatabase(db_path)
    db.initialize()
    techs = db.get_technologies("pallets", "flask", "oldsha")
    assert techs is not None
    assert len(techs) == 1
    assert techs[0].name == "Flask"
    assert techs[0].context == TechnologyContext.CORE_RUNTIME


def test_technology_contextual_classification_for_examples_and_tests() -> None:
    detector = TechnologyDetector()
    results = detector.detect(
        manifest_contents={
            "examples/celery/requirements.txt": "celery==5.2.7\nredis==4.5.4\n",
            "pyproject.toml": """
[project]
name = "demo"
dependencies = ["flask>=3.0"]

[project.optional-dependencies]
test = ["pytest>=8.0"]
dev = ["ruff>=0.5"]
""",
            "Dockerfile": "FROM python:3.12-slim\n",
        }
    )
    by_name = {t.name: t for t in results}
    assert by_name["Celery"].context == TechnologyContext.EXAMPLE_OR_DEMO
    assert by_name["Redis"].context == TechnologyContext.EXAMPLE_OR_DEMO
    assert by_name["Flask"].context == TechnologyContext.CORE_RUNTIME
    assert by_name["pytest"].context == TechnologyContext.TESTING
    assert by_name["Ruff"].context == TechnologyContext.DEVELOPMENT
    assert by_name["Docker"].context == TechnologyContext.BUILD_OR_DEPLOYMENT
