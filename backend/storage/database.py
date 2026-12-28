"""Idempotent SQLite persistence layer using Python's standard library."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from backend.models.repository import (
    EvidenceClassification,
    RepositoryProfile,
    Technology,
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
    FOREIGN KEY(version_id) REFERENCES repository_versions(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_repo_versions_repo_indexed
    ON repository_versions(repository_id, indexed_at DESC);

CREATE INDEX IF NOT EXISTS idx_repo_files_version
    ON repository_files(version_id);

CREATE INDEX IF NOT EXISTS idx_technologies_version
    ON technologies(version_id);
"""


class RepositoryDatabase:
    """SQLite database for storing versioned repository profiles, files, and technologies."""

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
        """Create database tables and indexes if they do not exist."""
        with self._connect() as conn:
            conn.executescript(_SCHEMA_SQL)

    def save_profile(self, profile: RepositoryProfile) -> None:
        """Persist a repository profile idempotently, keyed by (owner, repo, commit_sha)."""
        now_iso = datetime.now(timezone.utc).isoformat()
        owner = profile.identity.owner
        repo = profile.identity.repo
        owner_lower = owner.lower()
        repo_lower = repo.lower()
        profile_to_store = profile.model_copy(update={"from_cache": False})
        profile_json = profile_to_store.model_dump_json()

        with self._connect() as conn:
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
                (owner, repo, owner_lower, repo_lower, profile.identity.canonical_url, now_iso, now_iso),
            )
            repo_row = conn.execute(
                "SELECT id FROM repositories WHERE owner_lower = ? AND repo_lower = ?",
                (owner_lower, repo_lower),
            ).fetchone()
            assert repo_row is not None
            repository_id = int(repo_row["id"])

            conn.execute(
                """
                INSERT INTO repository_versions (
                    repository_id,
                    commit_sha,
                    status,
                    description,
                    default_branch,
                    profile_json,
                    tree_truncated,
                    total_files_discovered,
                    files_downloaded,
                    bytes_downloaded,
                    indexed_at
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

            # Replace file index and technologies atomically for this version.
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
                    confidence, evidence_classification
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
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
                    )
                    for t in profile.technologies
                ],
            )

    def get_profile_by_commit(
        self, owner: str, repo: str, commit_sha: str
    ) -> RepositoryProfile | None:
        """Retrieve a cached repository profile for an exact commit SHA."""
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
        """Retrieve the most recently indexed profile for a repository."""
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
        """Retrieve stored technologies for the specified commit or latest indexed version."""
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
                SELECT name, category, version, source_file, evidence, confidence, evidence_classification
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
            )
            for row in rows
        ]
