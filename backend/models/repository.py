"""Pydantic schemas for repository ingestion and analysis."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class IndexingStatus(str, Enum):
    """Status of repository indexing for a given commit."""

    PENDING = "pending"
    COMPLETE = "complete"
    PARTIAL = "partial"
    FAILED = "failed"


class RepositoryIdentity(BaseModel):
    """Normalized canonical identity of a public GitHub repository."""

    model_config = ConfigDict(frozen=True)

    owner: str = Field(..., min_length=1, description="GitHub repository owner or organization")
    repo: str = Field(..., min_length=1, description="GitHub repository name without .git suffix")
    canonical_url: str = Field(..., description="Normalized HTTPS GitHub repository URL")

    @property
    def full_name(self) -> str:
        return f"{self.owner}/{self.repo}"


class RepositoryMetadata(BaseModel):
    """Repository metadata returned by the GitHub REST API."""

    identity: RepositoryIdentity
    description: str | None = None
    default_branch: str
    commit_sha: str
    homepage_url: str | None = None
    topics: list[str] = Field(default_factory=list)
    license_spdx: str | None = None
    is_private: bool = False
    is_fork: bool = False
    is_archived: bool = False
    stargazers_count: int = 0
    forks_count: int = 0
    open_issues_count: int = 0
    size_kb: int = 0
    primary_language: str | None = None
    pushed_at: str | None = None
    updated_at: str | None = None


class RepositoryFile(BaseModel):
    """Indexed entry from a repository Git tree."""

    path: str
    size: int | None = None
    sha: str | None = None
    entry_type: Literal["blob", "tree"] = "blob"
    extension: str = ""
    included: bool = True
    exclusion_reason: str | None = None
    is_manifest: bool = False
    is_config: bool = False
    is_readme: bool = False
    is_entrypoint: bool = False
    content_downloaded: bool = False


class EvidenceClassification(str, Enum):
    """Distinguishes declared dependencies from confirmed usage."""

    CONFIRMED_USAGE = "confirmed_usage"
    DECLARED_DEPENDENCY = "declared_dependency"
    CONFIGURED_INFRASTRUCTURE = "configured_infrastructure"
    DETECTED_LANGUAGE = "detected_language"


class TechnologyContext(str, Enum):
    """Contextual role of a detected technology based on its source path and manifest section."""

    CORE_RUNTIME = "core_runtime"
    DEVELOPMENT = "development"
    TESTING = "testing"
    EXAMPLE_OR_DEMO = "example_or_demo"
    DOCUMENTATION = "documentation"
    BUILD_OR_DEPLOYMENT = "build_or_deployment"


class Technology(BaseModel):
    """Deterministically detected technology with source evidence."""

    name: str
    category: str
    version: str | None = None
    source_file: str
    evidence: str
    confidence: float = Field(..., ge=0.0, le=1.0)
    evidence_classification: EvidenceClassification = EvidenceClassification.DECLARED_DEPENDENCY
    context: TechnologyContext = TechnologyContext.CORE_RUNTIME


class RepositoryProfile(BaseModel):
    """Persisted, versioned profile of an indexed GitHub repository commit."""

    identity: RepositoryIdentity
    commit_sha: str
    status: IndexingStatus = IndexingStatus.COMPLETE
    description: str | None = None
    metadata: RepositoryMetadata
    readme: str | None = None
    readme_path: str | None = None
    files: list[RepositoryFile] = Field(default_factory=list)
    technologies: list[Technology] = Field(default_factory=list)
    languages: dict[str, int] = Field(default_factory=dict)
    deployment_urls: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    tree_truncated: bool = False
    total_files_discovered: int = 0
    files_included: int = 0
    files_excluded: int = 0
    files_downloaded: int = 0
    bytes_downloaded: int = 0
    indexed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    from_cache: bool = False


class IndexRepositoryRequest(BaseModel):
    """Request payload for POST /api/repositories/index."""

    url: str = Field(..., min_length=1, description="Public GitHub repository URL")
    force_refresh: bool = Field(
        default=False,
        description="Re-index even if the resolved commit SHA is already cached",
    )


class HealthResponse(BaseModel):
    """Response payload for GET /health."""

    status: str = "ok"
    service: str = "reposketch-ingestion"
    version: str = "0.1.0"
