"""Idempotent SQLite persistence layer with non-destructive migrations."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from backend.models.architecture import ArchitectureArtifact
from backend.models.audio import AudioArtifact
from backend.models.generation import GenerationMode, GenerationRecord, GenerationStatus, GenerationSummary
from backend.models.timeline import VideoTimeline
from backend.models.knowledge_graph import (
    AnalysisCoverage,
    EdgeType,
    GraphEdge,
    GraphEvidence,
    GraphEvidenceClassification,
    GraphNode,
    KnowledgeGraph,
    NodeType,
)
from backend.models.repository import (
    EvidenceClassification,
    RepositoryIdentity,
    RepositoryProfile,
    Technology,
    TechnologyContext,
)

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS repositories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner TEXT NOT NULL,
    repo TEXT NOT NULL,
    owner_lower TEXT NOT NULL,
    repo_lower TEXT NOT NULL,
    canonical_url TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(owner_lower, repo_lower)
);

CREATE TABLE IF NOT EXISTS repository_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    repository_id INTEGER NOT NULL,
    commit_sha TEXT NOT NULL,
    status TEXT NOT NULL,
    description TEXT,
    default_branch TEXT NOT NULL,
    profile_json TEXT NOT NULL,
    tree_truncated INTEGER NOT NULL DEFAULT 0,
    total_files_discovered INTEGER NOT NULL DEFAULT 0,
    files_downloaded INTEGER NOT NULL DEFAULT 0,
    bytes_downloaded INTEGER NOT NULL DEFAULT 0,
    indexed_at TEXT NOT NULL,
    FOREIGN KEY(repository_id) REFERENCES repositories(id) ON DELETE CASCADE,
    UNIQUE(repository_id, commit_sha)
);

CREATE TABLE IF NOT EXISTS repository_files (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    version_id INTEGER NOT NULL,
    path TEXT NOT NULL,
    size INTEGER,
    sha TEXT,
    entry_type TEXT NOT NULL,
    extension TEXT NOT NULL,
    included INTEGER NOT NULL,
    exclusion_reason TEXT,
    is_manifest INTEGER NOT NULL,
    is_config INTEGER NOT NULL,
    is_readme INTEGER NOT NULL,
    is_entrypoint INTEGER NOT NULL,
    content_downloaded INTEGER NOT NULL,
    FOREIGN KEY(version_id) REFERENCES repository_versions(id) ON DELETE CASCADE,
    UNIQUE(version_id, path)
);

CREATE TABLE IF NOT EXISTS technologies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    version_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    version TEXT,
    source_file TEXT NOT NULL,
    evidence TEXT NOT NULL,
    confidence REAL NOT NULL,
    evidence_classification TEXT NOT NULL,
    context TEXT NOT NULL DEFAULT 'core_runtime',
    FOREIGN KEY(version_id) REFERENCES repository_versions(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS architecture_artifacts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    artifact_id TEXT NOT NULL UNIQUE,
    repository_id INTEGER NOT NULL,
    requested_commit_sha TEXT NOT NULL,
    provider_name TEXT NOT NULL,
    provider_status TEXT NOT NULL,
    provider_commit_sha TEXT,
    version_status TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1,
    artifact_json TEXT NOT NULL,
    retrieved_at TEXT NOT NULL,
    FOREIGN KEY(repository_id) REFERENCES repositories(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS knowledge_graphs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    graph_id TEXT NOT NULL UNIQUE,
    repository_id INTEGER NOT NULL,
    commit_sha TEXT NOT NULL,
    architecture_artifact_id TEXT,
    coverage_json TEXT NOT NULL,
    limitations_json TEXT NOT NULL,
    generated_at TEXT NOT NULL,
    FOREIGN KEY(repository_id) REFERENCES repositories(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS graph_nodes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    graph_db_id INTEGER NOT NULL,
    node_id TEXT NOT NULL,
    node_type TEXT NOT NULL,
    label TEXT NOT NULL,
    properties_json TEXT NOT NULL,
    evidence_classification TEXT NOT NULL,
    evidence_json TEXT NOT NULL,
    FOREIGN KEY(graph_db_id) REFERENCES knowledge_graphs(id) ON DELETE CASCADE,
    UNIQUE(graph_db_id, node_id)
);

CREATE TABLE IF NOT EXISTS graph_edges (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    graph_db_id INTEGER NOT NULL,
    edge_id TEXT NOT NULL,
    source_id TEXT NOT NULL,
    target_id TEXT NOT NULL,
    edge_type TEXT NOT NULL,
    label TEXT,
    properties_json TEXT NOT NULL,
    evidence_classification TEXT NOT NULL,
    evidence_json TEXT NOT NULL,
    FOREIGN KEY(graph_db_id) REFERENCES knowledge_graphs(id) ON DELETE CASCADE,
    UNIQUE(graph_db_id, edge_id)
);

CREATE INDEX IF NOT EXISTS idx_repo_versions_repo_indexed
    ON repository_versions(repository_id, indexed_at DESC);

CREATE INDEX IF NOT EXISTS idx_repo_files_version
    ON repository_files(version_id);

CREATE INDEX IF NOT EXISTS idx_technologies_version
    ON technologies(version_id);

CREATE INDEX IF NOT EXISTS idx_arch_repo_commit
    ON architecture_artifacts(repository_id, requested_commit_sha, is_active, retrieved_at DESC);

CREATE INDEX IF NOT EXISTS idx_kg_repo_commit
    ON knowledge_graphs(repository_id, commit_sha, generated_at DESC);

CREATE INDEX IF NOT EXISTS idx_graph_nodes_graph
    ON graph_nodes(graph_db_id);

CREATE INDEX IF NOT EXISTS idx_graph_edges_graph
    ON graph_edges(graph_db_id);

CREATE TABLE IF NOT EXISTS storyboard_generations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    storyboard_id TEXT NOT NULL UNIQUE,
    repository_id INTEGER NOT NULL,
    commit_sha TEXT NOT NULL,
    mode TEXT NOT NULL,
    selected_component_id TEXT,
    status TEXT NOT NULL,
    provider_name TEXT NOT NULL,
    model_name TEXT NOT NULL,
    is_mock INTEGER NOT NULL DEFAULT 0,
    prompt_version TEXT NOT NULL,
    context_fingerprint TEXT NOT NULL,
    architecture_artifact_id TEXT,
    architecture_fingerprint TEXT,
    record_json TEXT NOT NULL,
    chapter_count INTEGER NOT NULL DEFAULT 0,
    scene_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    FOREIGN KEY(repository_id) REFERENCES repositories(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_storyboard_repo_created
    ON storyboard_generations(repository_id, created_at DESC);

CREATE TABLE IF NOT EXISTS llm_usage_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    generation_id TEXT NOT NULL,
    chapter_id TEXT,
    task_type TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    reasoning_tokens INTEGER,
    total_tokens INTEGER NOT NULL DEFAULT 0,
    usage_source TEXT NOT NULL,
    latency_ms REAL NOT NULL DEFAULT 0.0,
    retry_count INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    error_category TEXT,
    error_message TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS generation_checkpoints (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    checkpoint_key TEXT NOT NULL UNIQUE,
    generation_id TEXT NOT NULL,
    stage TEXT NOT NULL,
    chapter_id TEXT,
    scene_id TEXT,
    context_fingerprint TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    provider_name TEXT NOT NULL,
    model_name TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_llm_usage_gen
    ON llm_usage_records(generation_id);

CREATE INDEX IF NOT EXISTS idx_checkpoints_lookup
    ON generation_checkpoints(generation_id, stage, chapter_id, scene_id);

CREATE TABLE IF NOT EXISTS audio_artifacts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    artifact_id TEXT NOT NULL UNIQUE,
    cache_key TEXT NOT NULL,
    storyboard_id TEXT NOT NULL,
    scene_id TEXT NOT NULL,
    chapter_id TEXT,
    status TEXT NOT NULL,
    provider TEXT NOT NULL,
    voice TEXT NOT NULL,
    audio_path TEXT,
    measured_duration_seconds REAL,
    timing_provenance TEXT NOT NULL,
    artifact_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_audio_storyboard
    ON audio_artifacts(storyboard_id, scene_id);

CREATE INDEX IF NOT EXISTS idx_audio_cache_key
    ON audio_artifacts(cache_key, status);

CREATE TABLE IF NOT EXISTS video_timelines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    storyboard_id TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL,
    total_duration_seconds REAL NOT NULL DEFAULT 0.0,
    timeline_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS screenshot_artifacts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    artifact_id TEXT NOT NULL UNIQUE,
    cache_key TEXT NOT NULL,
    owner_lower TEXT NOT NULL,
    repo_lower TEXT NOT NULL,
    commit_sha TEXT NOT NULL,
    original_url TEXT NOT NULL,
    capture_status TEXT NOT NULL,
    artifact_json TEXT NOT NULL,
    captured_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_screenshots_repo
    ON screenshot_artifacts(owner_lower, repo_lower, captured_at);

CREATE INDEX IF NOT EXISTS idx_screenshots_cache_key
    ON screenshot_artifacts(cache_key, capture_status);

CREATE TABLE IF NOT EXISTS video_generation_jobs (
    job_id TEXT PRIMARY KEY,
    owner_lower TEXT NOT NULL DEFAULT '',
    repo_lower TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    current_stage TEXT,
    locked_by TEXT,
    job_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS video_job_stages (
    job_id TEXT NOT NULL,
    stage TEXT NOT NULL,
    status TEXT NOT NULL,
    stage_json TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (job_id, stage)
);

CREATE INDEX IF NOT EXISTS idx_video_jobs_status
    ON video_generation_jobs(status, updated_at);
"""


class RepositoryDatabase:
    """SQLite database for repository profiles, architecture artifacts, and knowledge graphs."""

    def __init__(self, database_path: Path | str) -> None:
        self._path = Path(database_path)

    @property
    def path(self) -> Path:
        return self._path

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self._path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA journal_mode = WAL;")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def initialize(self) -> None:
        """Create tables and apply non-destructive migrations to existing databases."""
        with self._connect() as conn:
            conn.executescript(_SCHEMA_SQL)
            self._migrate_technologies_context(conn)

    def _migrate_technologies_context(self, conn: sqlite3.Connection) -> None:
        """Add the `context` column to pre-Milestone-2 `technologies` tables safely."""
        cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(technologies)").fetchall()
        }
        if "context" not in cols:
            conn.execute(
                "ALTER TABLE technologies ADD COLUMN context TEXT NOT NULL DEFAULT 'core_runtime'"
            )

    def _ensure_repository_row(
        self, conn: sqlite3.Connection, identity: RepositoryIdentity
    ) -> int:
        now_iso = datetime.now(timezone.utc).isoformat()
        owner_lower = identity.owner.lower()
        repo_lower = identity.repo.lower()
        conn.execute(
            """
            INSERT INTO repositories (owner, repo, owner_lower, repo_lower, canonical_url, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(owner_lower, repo_lower) DO UPDATE SET
                owner = excluded.owner,
                repo = excluded.repo,
                canonical_url = excluded.canonical_url,
                updated_at = excluded.updated_at
            """,
            (
                identity.owner,
                identity.repo,
                owner_lower,
                repo_lower,
                identity.canonical_url,
                now_iso,
                now_iso,
            ),
        )
        row = conn.execute(
            "SELECT id FROM repositories WHERE owner_lower = ? AND repo_lower = ?",
            (owner_lower, repo_lower),
        ).fetchone()
        assert row is not None
        return int(row["id"])

    def save_profile(self, profile: RepositoryProfile) -> None:
        """Persist a repository profile idempotently, keyed by (owner, repo, commit_sha)."""
        profile_to_store = profile.model_copy(update={"from_cache": False})
        profile_json = profile_to_store.model_dump_json()

        with self._connect() as conn:
            repository_id = self._ensure_repository_row(conn, profile.identity)

            conn.execute(
                """
                INSERT INTO repository_versions (
                    repository_id, commit_sha, status, description, default_branch,
                    profile_json, tree_truncated, total_files_discovered,
                    files_downloaded, bytes_downloaded, indexed_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(repository_id, commit_sha) DO UPDATE SET
                    status = excluded.status,
                    description = excluded.description,
                    default_branch = excluded.default_branch,
                    profile_json = excluded.profile_json,
                    tree_truncated = excluded.tree_truncated,
                    total_files_discovered = excluded.total_files_discovered,
                    files_downloaded = excluded.files_downloaded,
                    bytes_downloaded = excluded.bytes_downloaded,
                    indexed_at = excluded.indexed_at
                """,
                (
                    repository_id,
                    profile.commit_sha,
                    profile.status.value,
                    profile.description,
                    profile.metadata.default_branch,
                    profile_json,
                    int(profile.tree_truncated),
                    profile.total_files_discovered,
                    profile.files_downloaded,
                    profile.bytes_downloaded,
                    profile.indexed_at.isoformat(),
                ),
            )

            version_row = conn.execute(
                "SELECT id FROM repository_versions WHERE repository_id = ? AND commit_sha = ?",
                (repository_id, profile.commit_sha),
            ).fetchone()
            assert version_row is not None
            version_id = int(version_row["id"])

            conn.execute("DELETE FROM repository_files WHERE version_id = ?", (version_id,))
            conn.executemany(
                """
                INSERT INTO repository_files (
                    version_id, path, size, sha, entry_type, extension, included,
                    exclusion_reason, is_manifest, is_config, is_readme, is_entrypoint,
                    content_downloaded
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        version_id,
                        f.path,
                        f.size,
                        f.sha,
                        f.entry_type,
                        f.extension,
                        int(f.included),
                        f.exclusion_reason,
                        int(f.is_manifest),
                        int(f.is_config),
                        int(f.is_readme),
                        int(f.is_entrypoint),
                        int(f.content_downloaded),
                    )
                    for f in profile.files
                ],
            )

            conn.execute("DELETE FROM technologies WHERE version_id = ?", (version_id,))
            conn.executemany(
                """
                INSERT INTO technologies (
                    version_id, name, category, version, source_file, evidence,
                    confidence, evidence_classification, context
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        version_id,
                        t.name,
                        t.category,
                        t.version,
                        t.source_file,
                        t.evidence,
                        t.confidence,
                        t.evidence_classification.value,
                        t.context.value,
                    )
                    for t in profile.technologies
                ],
            )

    def get_profile_by_commit(
        self, owner: str, repo: str, commit_sha: str
    ) -> RepositoryProfile | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT v.profile_json
                FROM repository_versions v
                JOIN repositories r ON r.id = v.repository_id
                WHERE r.owner_lower = ? AND r.repo_lower = ? AND v.commit_sha = ?
                LIMIT 1
                """,
                (owner.lower(), repo.lower(), commit_sha),
            ).fetchone()
        if row is None:
            return None
        profile = RepositoryProfile.model_validate_json(row["profile_json"])
        return profile.model_copy(update={"from_cache": True})

    def get_latest_profile(self, owner: str, repo: str) -> RepositoryProfile | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT v.profile_json
                FROM repository_versions v
                JOIN repositories r ON r.id = v.repository_id
                WHERE r.owner_lower = ? AND r.repo_lower = ?
                ORDER BY v.indexed_at DESC, v.id DESC
                LIMIT 1
                """,
                (owner.lower(), repo.lower()),
            ).fetchone()
        if row is None:
            return None
        profile = RepositoryProfile.model_validate_json(row["profile_json"])
        return profile.model_copy(update={"from_cache": True})

    def get_technologies(
        self, owner: str, repo: str, commit_sha: str | None = None
    ) -> list[Technology] | None:
        with self._connect() as conn:
            if commit_sha is not None:
                version_row = conn.execute(
                    """
                    SELECT v.id
                    FROM repository_versions v
                    JOIN repositories r ON r.id = v.repository_id
                    WHERE r.owner_lower = ? AND r.repo_lower = ? AND v.commit_sha = ?
                    LIMIT 1
                    """,
                    (owner.lower(), repo.lower(), commit_sha),
                ).fetchone()
            else:
                version_row = conn.execute(
                    """
                    SELECT v.id
                    FROM repository_versions v
                    JOIN repositories r ON r.id = v.repository_id
                    WHERE r.owner_lower = ? AND r.repo_lower = ?
                    ORDER BY v.indexed_at DESC, v.id DESC
                    LIMIT 1
                    """,
                    (owner.lower(), repo.lower()),
                ).fetchone()

            if version_row is None:
                return None

            rows = conn.execute(
                """
                SELECT name, category, version, source_file, evidence, confidence,
                       evidence_classification, context
                FROM technologies
                WHERE version_id = ?
                ORDER BY category ASC, confidence DESC, LOWER(name) ASC
                """,
                (int(version_row["id"]),),
            ).fetchall()

        return [
            Technology(
                name=row["name"],
                category=row["category"],
                version=row["version"],
                source_file=row["source_file"],
                evidence=row["evidence"],
                confidence=float(row["confidence"]),
                evidence_classification=EvidenceClassification(row["evidence_classification"]),
                context=TechnologyContext(row["context"] or "core_runtime"),
            )
            for row in rows
        ]

    # --- Milestone 2: Architecture artifact persistence ---

    def save_architecture(
        self,
        artifact: ArchitectureArtifact,
        *,
        make_active: bool = True,
    ) -> None:
        """Persist an architecture artifact idempotently while preserving history/provenance."""
        artifact_json = artifact.model_copy(update={"from_cache": False}).model_dump_json()
        with self._connect() as conn:
            repository_id = self._ensure_repository_row(conn, artifact.identity)
            if make_active:
                conn.execute(
                    """
                    UPDATE architecture_artifacts
                    SET is_active = 0
                    WHERE repository_id = ? AND requested_commit_sha = ?
                    """,
                    (repository_id, artifact.requested_commit_sha),
                )
            conn.execute(
                """
                INSERT INTO architecture_artifacts (
                    artifact_id, repository_id, requested_commit_sha, provider_name,
                    provider_status, provider_commit_sha, version_status,
                    is_active, artifact_json, retrieved_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(artifact_id) DO UPDATE SET
                    provider_status = excluded.provider_status,
                    version_status = excluded.version_status,
                    is_active = excluded.is_active,
                    artifact_json = excluded.artifact_json,
                    retrieved_at = excluded.retrieved_at
                """,
                (
                    artifact.artifact_id,
                    repository_id,
                    artifact.requested_commit_sha,
                    artifact.provider_name,
                    artifact.provider_status.value,
                    artifact.provider_commit_sha,
                    artifact.version_status.value,
                    int(make_active),
                    artifact_json,
                    artifact.retrieved_at.isoformat(),
                ),
            )

    def get_latest_architecture(
        self,
        owner: str,
        repo: str,
        commit_sha: str | None = None,
    ) -> ArchitectureArtifact | None:
        with self._connect() as conn:
            if commit_sha is not None:
                row = conn.execute(
                    """
                    SELECT a.artifact_json
                    FROM architecture_artifacts a
                    JOIN repositories r ON r.id = a.repository_id
                    WHERE r.owner_lower = ? AND r.repo_lower = ? AND a.requested_commit_sha = ?
                    ORDER BY a.is_active DESC, a.retrieved_at DESC, a.id DESC
                    LIMIT 1
                    """,
                    (owner.lower(), repo.lower(), commit_sha),
                ).fetchone()
            else:
                row = conn.execute(
                    """
                    SELECT a.artifact_json
                    FROM architecture_artifacts a
                    JOIN repositories r ON r.id = a.repository_id
                    WHERE r.owner_lower = ? AND r.repo_lower = ?
                    ORDER BY a.is_active DESC, a.retrieved_at DESC, a.id DESC
                    LIMIT 1
                    """,
                    (owner.lower(), repo.lower()),
                ).fetchone()
        if row is None:
            return None
        artifact = ArchitectureArtifact.model_validate_json(row["artifact_json"])
        return artifact.model_copy(update={"from_cache": True})

    def list_architecture_artifacts(
        self, owner: str, repo: str
    ) -> list[ArchitectureArtifact]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT a.artifact_json
                FROM architecture_artifacts a
                JOIN repositories r ON r.id = a.repository_id
                WHERE r.owner_lower = ? AND r.repo_lower = ?
                ORDER BY a.retrieved_at DESC, a.id DESC
                """,
                (owner.lower(), repo.lower()),
            ).fetchall()
        return [
            ArchitectureArtifact.model_validate_json(row["artifact_json"]).model_copy(
                update={"from_cache": True}
            )
            for row in rows
        ]

    # --- Milestone 2: Knowledge graph persistence ---

    def save_knowledge_graph(self, kg: KnowledgeGraph) -> None:
        """Persist a KnowledgeGraph idempotently in a single transaction."""
        with self._connect() as conn:
            repository_id = self._ensure_repository_row(conn, kg.identity)
            conn.execute(
                """
                INSERT INTO knowledge_graphs (
                    graph_id, repository_id, commit_sha, architecture_artifact_id,
                    coverage_json, limitations_json, generated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(graph_id) DO UPDATE SET
                    architecture_artifact_id = excluded.architecture_artifact_id,
                    coverage_json = excluded.coverage_json,
                    limitations_json = excluded.limitations_json,
                    generated_at = excluded.generated_at
                """,
                (
                    kg.graph_id,
                    repository_id,
                    kg.commit_sha,
                    kg.architecture_artifact_id,
                    kg.coverage.model_dump_json(),
                    json.dumps(kg.limitations),
                    kg.generated_at.isoformat(),
                ),
            )
            row = conn.execute(
                "SELECT id FROM knowledge_graphs WHERE graph_id = ?",
                (kg.graph_id,),
            ).fetchone()
            assert row is not None
            graph_db_id = int(row["id"])

            conn.execute("DELETE FROM graph_nodes WHERE graph_db_id = ?", (graph_db_id,))
            conn.executemany(
                """
                INSERT INTO graph_nodes (
                    graph_db_id, node_id, node_type, label,
                    properties_json, evidence_classification, evidence_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        graph_db_id,
                        n.id,
                        n.node_type.value,
                        n.label,
                        json.dumps(n.properties),
                        n.evidence_classification.value,
                        json.dumps([e.model_dump() for e in n.evidence]),
                    )
                    for n in kg.nodes
                ],
            )

            conn.execute("DELETE FROM graph_edges WHERE graph_db_id = ?", (graph_db_id,))
            conn.executemany(
                """
                INSERT INTO graph_edges (
                    graph_db_id, edge_id, source_id, target_id, edge_type,
                    label, properties_json, evidence_classification, evidence_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        graph_db_id,
                        e.id,
                        e.source_id,
                        e.target_id,
                        e.edge_type.value,
                        e.label,
                        json.dumps(e.properties),
                        e.evidence_classification.value,
                        json.dumps([ev.model_dump() for ev in e.evidence]),
                    )
                    for e in kg.edges
                ],
            )

    def get_latest_knowledge_graph(
        self,
        owner: str,
        repo: str,
        commit_sha: str | None = None,
    ) -> KnowledgeGraph | None:
        with self._connect() as conn:
            if commit_sha is not None:
                graph_row = conn.execute(
                    """
                    SELECT g.*, r.owner, r.repo, r.canonical_url
                    FROM knowledge_graphs g
                    JOIN repositories r ON r.id = g.repository_id
                    WHERE r.owner_lower = ? AND r.repo_lower = ? AND g.commit_sha = ?
                    ORDER BY g.generated_at DESC, g.id DESC
                    LIMIT 1
                    """,
                    (owner.lower(), repo.lower(), commit_sha),
                ).fetchone()
            else:
                graph_row = conn.execute(
                    """
                    SELECT g.*, r.owner, r.repo, r.canonical_url
                    FROM knowledge_graphs g
                    JOIN repositories r ON r.id = g.repository_id
                    WHERE r.owner_lower = ? AND r.repo_lower = ?
                    ORDER BY g.generated_at DESC, g.id DESC
                    LIMIT 1
                    """,
                    (owner.lower(), repo.lower()),
                ).fetchone()

            if graph_row is None:
                return None

            graph_db_id = int(graph_row["id"])
            node_rows = conn.execute(
                """
                SELECT node_id, node_type, label, properties_json, evidence_classification, evidence_json
                FROM graph_nodes
                WHERE graph_db_id = ?
                ORDER BY node_id ASC
                """,
                (graph_db_id,),
            ).fetchall()
            edge_rows = conn.execute(
                """
                SELECT edge_id, source_id, target_id, edge_type, label, properties_json,
                       evidence_classification, evidence_json
                FROM graph_edges
                WHERE graph_db_id = ?
                ORDER BY edge_id ASC
                """,
                (graph_db_id,),
            ).fetchall()

        nodes = [
            GraphNode(
                id=r["node_id"],
                node_type=NodeType(r["node_type"]),
                label=r["label"],
                properties=json.loads(r["properties_json"]),
                evidence_classification=GraphEvidenceClassification(r["evidence_classification"]),
                evidence=[GraphEvidence.model_validate(item) for item in json.loads(r["evidence_json"])],
            )
            for r in node_rows
        ]
        edges = [
            GraphEdge(
                id=r["edge_id"],
                source_id=r["source_id"],
                target_id=r["target_id"],
                edge_type=EdgeType(r["edge_type"]),
                label=r["label"],
                properties=json.loads(r["properties_json"]),
                evidence_classification=GraphEvidenceClassification(r["evidence_classification"]),
                evidence=[GraphEvidence.model_validate(item) for item in json.loads(r["evidence_json"])],
            )
            for r in edge_rows
        ]

        return KnowledgeGraph(
            graph_id=graph_row["graph_id"],
            identity=RepositoryIdentity(
                owner=graph_row["owner"],
                repo=graph_row["repo"],
                canonical_url=graph_row["canonical_url"],
            ),
            commit_sha=graph_row["commit_sha"],
            architecture_artifact_id=graph_row["architecture_artifact_id"],
            generated_at=datetime.fromisoformat(graph_row["generated_at"]),
            coverage=AnalysisCoverage.model_validate_json(graph_row["coverage_json"]),
            limitations=json.loads(graph_row["limitations_json"]),
            nodes=nodes,
            edges=edges,
        )

    # --- Milestone 3: Storyboard generation persistence ---

    def save_generation_record(self, record: GenerationRecord) -> None:
        """Persist a generation record idempotently. Never stores API keys."""
        to_store = record.model_copy(update={"from_cache": False})
        chapter_count = len(record.storyboard.chapters) if record.storyboard else 0
        scene_count = (
            sum(len(ch.scenes) for ch in record.storyboard.chapters)
            if record.storyboard
            else 0
        )
        with self._connect() as conn:
            repository_id = self._ensure_repository_row(conn, record.identity)
            conn.execute(
                """
                INSERT INTO storyboard_generations (
                    storyboard_id, repository_id, commit_sha, mode,
                    selected_component_id, status, provider_name, model_name,
                    is_mock, prompt_version, context_fingerprint,
                    architecture_artifact_id, architecture_fingerprint,
                    record_json, chapter_count, scene_count, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(storyboard_id) DO UPDATE SET
                    status = excluded.status,
                    record_json = excluded.record_json,
                    chapter_count = excluded.chapter_count,
                    scene_count = excluded.scene_count,
                    created_at = excluded.created_at
                """,
                (
                    record.storyboard_id,
                    repository_id,
                    record.commit_sha,
                    record.mode.value,
                    record.selected_component_id,
                    record.status.value,
                    record.provider_name,
                    record.model_name,
                    int(record.is_mock),
                    record.prompt_version,
                    record.context_fingerprint,
                    record.architecture_artifact_id,
                    record.architecture_fingerprint,
                    to_store.model_dump_json(),
                    chapter_count,
                    scene_count,
                    record.created_at.isoformat(),
                ),
            )

    def get_generation_record(self, storyboard_id: str) -> GenerationRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT record_json FROM storyboard_generations WHERE storyboard_id = ? LIMIT 1",
                (storyboard_id,),
            ).fetchone()
        if row is None:
            return None
        return GenerationRecord.model_validate_json(row["record_json"])

    def list_generation_summaries(self, owner: str, repo: str) -> list[GenerationSummary]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT s.storyboard_id, s.mode, s.selected_component_id, s.commit_sha,
                       s.status, s.provider_name, s.model_name, s.is_mock,
                       s.chapter_count, s.scene_count, s.created_at
                FROM storyboard_generations s
                JOIN repositories r ON r.id = s.repository_id
                WHERE r.owner_lower = ? AND r.repo_lower = ?
                ORDER BY s.created_at DESC, s.id DESC
                """,
                (owner.lower(), repo.lower()),
            ).fetchall()
        return [
            GenerationSummary(
                storyboard_id=row["storyboard_id"],
                mode=GenerationMode(row["mode"]),
                selected_component_id=row["selected_component_id"],
                commit_sha=row["commit_sha"],
                status=GenerationStatus(row["status"]),
                provider_name=row["provider_name"],
                model_name=row["model_name"],
                is_mock=bool(row["is_mock"]),
                chapter_count=int(row["chapter_count"]),
                scene_count=int(row["scene_count"]),
                created_at=datetime.fromisoformat(row["created_at"]),
            )
            for row in rows
        ]

    # --- Milestone 3.1: Token accounting & resumable checkpoints ---

    def save_llm_usage_records(self, records: list[dict]) -> None:
        if not records:
            return
        with self._connect() as conn:
            conn.executemany(
                """
                INSERT INTO llm_usage_records (
                    generation_id, chapter_id, task_type, provider, model,
                    input_tokens, output_tokens, reasoning_tokens, total_tokens,
                    usage_source, latency_ms, retry_count, status,
                    error_category, error_message, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        r["generation_id"],
                        r.get("chapter_id"),
                        r["task_type"],
                        r["provider"],
                        r["model"],
                        int(r.get("input_tokens", 0)),
                        int(r.get("output_tokens", 0)),
                        r.get("reasoning_tokens"),
                        int(r.get("total_tokens", 0)),
                        r.get("usage_source", "reported"),
                        float(r.get("latency_ms", 0.0)),
                        int(r.get("retry_count", 0)),
                        r.get("status", "success"),
                        r.get("error_category"),
                        r.get("error_message"),
                        r["created_at"] if isinstance(r["created_at"], str) else r["created_at"].isoformat(),
                    )
                    for r in records
                ],
            )

    def get_llm_usage_records(self, generation_id: str) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM llm_usage_records WHERE generation_id = ? ORDER BY id ASC",
                (generation_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def save_generation_checkpoint(
        self,
        *,
        checkpoint_key: str,
        generation_id: str,
        stage: str,
        chapter_id: str | None,
        scene_id: str | None,
        context_fingerprint: str,
        prompt_version: str,
        provider_name: str,
        model_name: str,
        payload_json: str,
    ) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO generation_checkpoints (
                    checkpoint_key, generation_id, stage, chapter_id, scene_id,
                    context_fingerprint, prompt_version, provider_name, model_name,
                    payload_json, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(checkpoint_key) DO UPDATE SET
                    provider_name = excluded.provider_name,
                    model_name = excluded.model_name,
                    payload_json = excluded.payload_json,
                    created_at = excluded.created_at
                """,
                (
                    checkpoint_key,
                    generation_id,
                    stage,
                    chapter_id,
                    scene_id,
                    context_fingerprint,
                    prompt_version,
                    provider_name,
                    model_name,
                    payload_json,
                    now_iso,
                ),
            )

    def get_generation_checkpoint(
        self,
        *,
        generation_id: str,
        stage: str,
        chapter_id: str | None,
        scene_id: str | None,
        context_fingerprint: str,
        prompt_version: str,
    ) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT provider_name, model_name, payload_json
                FROM generation_checkpoints
                WHERE generation_id = ?
                  AND stage = ?
                  AND COALESCE(chapter_id, '') = COALESCE(?, '')
                  AND COALESCE(scene_id, '') = COALESCE(?, '')
                  AND context_fingerprint = ?
                  AND prompt_version = ?
                ORDER BY id DESC
                LIMIT 1
                """,
                (generation_id, stage, chapter_id, scene_id, context_fingerprint, prompt_version),
            ).fetchone()
        return dict(row) if row is not None else None

    # ------------------------------------------------------------------
    # Milestone 5: Audio artifacts & video timelines
    # ------------------------------------------------------------------

    def save_audio_artifact(self, artifact: AudioArtifact) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO audio_artifacts (
                    artifact_id, cache_key, storyboard_id, scene_id, chapter_id,
                    status, provider, voice, audio_path, measured_duration_seconds,
                    timing_provenance, artifact_json, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(artifact_id) DO UPDATE SET
                    status = excluded.status,
                    audio_path = excluded.audio_path,
                    measured_duration_seconds = excluded.measured_duration_seconds,
                    timing_provenance = excluded.timing_provenance,
                    artifact_json = excluded.artifact_json,
                    created_at = excluded.created_at
                """,
                (
                    artifact.artifact_id,
                    artifact.cache_key,
                    artifact.storyboard_id,
                    artifact.scene_id,
                    artifact.chapter_id,
                    artifact.status.value,
                    artifact.voice_config.provider,
                    artifact.voice_config.voice,
                    artifact.audio_path,
                    artifact.measured_duration_seconds,
                    artifact.timing_provenance.value,
                    artifact.model_dump_json(),
                    now_iso,
                ),
            )

    def get_audio_artifacts_for_storyboard(self, storyboard_id: str) -> list[AudioArtifact]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT artifact_json
                FROM audio_artifacts
                WHERE storyboard_id = ?
                ORDER BY id ASC
                """,
                (storyboard_id,),
            ).fetchall()
        # Keep the latest artifact per scene_id
        by_scene: dict[str, AudioArtifact] = {}
        for row in rows:
            art = AudioArtifact.model_validate_json(row["artifact_json"])
            by_scene[art.scene_id] = art
        return list(by_scene.values())

    def get_audio_artifact_by_cache_key(self, cache_key: str) -> AudioArtifact | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT artifact_json
                FROM audio_artifacts
                WHERE cache_key = ? AND status = 'complete'
                ORDER BY id DESC
                LIMIT 1
                """,
                (cache_key,),
            ).fetchone()
        return AudioArtifact.model_validate_json(row["artifact_json"]) if row is not None else None

    def save_video_timeline(self, timeline: VideoTimeline) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO video_timelines (
                    storyboard_id, status, total_duration_seconds, timeline_json, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(storyboard_id) DO UPDATE SET
                    status = excluded.status,
                    total_duration_seconds = excluded.total_duration_seconds,
                    timeline_json = excluded.timeline_json,
                    updated_at = excluded.updated_at
                """,
                (
                    timeline.storyboard_id,
                    timeline.status.value,
                    timeline.total_duration_seconds,
                    timeline.model_dump_json(),
                    now_iso,
                    now_iso,
                ),
            )

    def get_video_timeline(self, storyboard_id: str) -> VideoTimeline | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT timeline_json FROM video_timelines WHERE storyboard_id = ?",
                (storyboard_id,),
            ).fetchone()
        return VideoTimeline.model_validate_json(row["timeline_json"]) if row is not None else None

    # ------------------------------------------------------------------
    # Milestone 7: Application Screenshot Artifacts
    # ------------------------------------------------------------------

    def save_screenshot_artifact(self, artifact) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO screenshot_artifacts (
                    artifact_id, cache_key, owner_lower, repo_lower, commit_sha,
                    original_url, capture_status, artifact_json, captured_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(artifact_id) DO UPDATE SET
                    capture_status = excluded.capture_status,
                    artifact_json = excluded.artifact_json,
                    captured_at = excluded.captured_at
                """,
                (
                    artifact.artifact_id,
                    artifact.cache_key,
                    artifact.identity.owner.lower(),
                    artifact.identity.repo.lower(),
                    artifact.commit_sha,
                    artifact.original_url,
                    artifact.capture_status.value,
                    artifact.model_dump_json(),
                    artifact.captured_at.isoformat(),
                ),
            )

    def get_screenshot_artifact(self, artifact_id: str):
        from backend.models.application import ScreenshotArtifact

        with self._connect() as conn:
            row = conn.execute(
                "SELECT artifact_json FROM screenshot_artifacts WHERE artifact_id = ?",
                (artifact_id,),
            ).fetchone()
        return ScreenshotArtifact.model_validate_json(row["artifact_json"]) if row is not None else None

    def get_screenshot_by_cache_key(self, cache_key: str):
        from backend.models.application import ScreenshotArtifact

        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT artifact_json FROM screenshot_artifacts
                WHERE cache_key = ?
                ORDER BY captured_at DESC LIMIT 1
                """,
                (cache_key,),
            ).fetchone()
        return ScreenshotArtifact.model_validate_json(row["artifact_json"]) if row is not None else None

    def list_screenshot_artifacts(self, owner: str, repo: str):
        from backend.models.application import ScreenshotArtifact

        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT artifact_json FROM screenshot_artifacts
                WHERE owner_lower = ? AND repo_lower = ?
                ORDER BY captured_at DESC
                """,
                (owner.lower(), repo.lower()),
            ).fetchall()
        return [ScreenshotArtifact.model_validate_json(r["artifact_json"]) for r in rows]

    # ------------------------------------------------------------------
    # Milestone 9: Persistent Video Generation Jobs & Stage Checkpoints
    # ------------------------------------------------------------------

    def save_video_job(self, job) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO video_generation_jobs (
                    job_id, owner_lower, repo_lower, status, current_stage,
                    locked_by, job_json, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(job_id) DO UPDATE SET
                    owner_lower = excluded.owner_lower,
                    repo_lower = excluded.repo_lower,
                    status = excluded.status,
                    current_stage = excluded.current_stage,
                    locked_by = excluded.locked_by,
                    job_json = excluded.job_json,
                    updated_at = excluded.updated_at
                """,
                (
                    job.job_id,
                    job.owner.lower(),
                    job.repo.lower(),
                    job.status.value,
                    job.current_stage.value if job.current_stage else None,
                    job.locked_by,
                    job.model_dump_json(),
                    job.created_at.isoformat(),
                    job.updated_at.isoformat(),
                ),
            )

    def get_video_job(self, job_id: str):
        from backend.models.video_job import JobStatus, VideoGenerationJob

        with self._connect() as conn:
            row = conn.execute(
                "SELECT job_json, status, locked_by FROM video_generation_jobs WHERE job_id = ?",
                (job_id,),
            ).fetchone()
        if row is None:
            return None
        job = VideoGenerationJob.model_validate_json(row["job_json"])
        job.status = JobStatus(row["status"])
        job.locked_by = row["locked_by"]
        return job

    def list_video_jobs(self, limit: int = 50):
        from backend.models.video_job import JobStatus, VideoGenerationJob

        with self._connect() as conn:
            rows = conn.execute(
                "SELECT job_json, status, locked_by FROM video_generation_jobs ORDER BY updated_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        out = []
        for r in rows:
            j = VideoGenerationJob.model_validate_json(r["job_json"])
            j.status = JobStatus(r["status"])
            j.locked_by = r["locked_by"]
            out.append(j)
        return out

    def claim_video_job(self, job_id: str, worker_id: str) -> bool:
        """Atomically lock a job so two workers never process it simultaneously."""
        with self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE video_generation_jobs
                SET locked_by = ?, status = 'running'
                WHERE job_id = ? AND (locked_by IS NULL OR locked_by = ?) AND status != 'cancelled'
                """,
                (worker_id, job_id, worker_id),
            )
            return cur.rowcount == 1

    def release_video_job_lock(self, job_id: str, worker_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE video_generation_jobs SET locked_by = NULL WHERE job_id = ? AND locked_by = ?",
                (job_id, worker_id),
            )

    def save_job_stage(self, stage_res) -> None:
        from datetime import datetime, timezone

        now_iso = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO video_job_stages (job_id, stage, status, stage_json, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(job_id, stage) DO UPDATE SET
                    status = excluded.status,
                    stage_json = excluded.stage_json,
                    updated_at = excluded.updated_at
                """,
                (
                    stage_res.job_id,
                    stage_res.stage.value,
                    stage_res.status.value,
                    stage_res.model_dump_json(),
                    now_iso,
                ),
            )

    def get_job_stages(self, job_id: str):
        from backend.models.video_job import STAGE_ORDER, StageExecutionResult

        order_map = {s.value: i for i, s in enumerate(STAGE_ORDER)}
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT stage_json FROM video_job_stages WHERE job_id = ?",
                (job_id,),
            ).fetchall()
        items = [StageExecutionResult.model_validate_json(r["stage_json"]) for r in rows]
        items.sort(key=lambda s: order_map.get(s.stage.value, 999))
        return items

    def mark_interrupted_jobs_paused(self) -> int:
        """Mark jobs left in 'running' after a crash/restart as 'paused' and clear stale locks."""
        with self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE video_generation_jobs
                SET status = 'paused', locked_by = NULL
                WHERE status = 'running'
                """
            )
            return cur.rowcount
