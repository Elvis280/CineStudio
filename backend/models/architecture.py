"""Pydantic schemas for architecture artifacts, components, and provenance."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum

from pydantic import BaseModel, Field

from backend.models.repository import RepositoryIdentity


class ArchitectureProviderStatus(str, Enum):
    """Availability status of an architecture provider artifact."""

    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"
    FAILED = "failed"
    MANUAL_IMPORT = "manual_import"


class VersionVerificationStatus(str, Enum):
    """Whether the provider artifact's source commit matches the indexed commit."""

    VERIFIED_MATCH = "verified_match"
    MISMATCH = "mismatch"
    UNKNOWN = "unknown"


class SourceReference(BaseModel):
    """A component reference to a file or directory path in the repository."""

    path: str
    validated: bool = False
    match_type: str = "unverified"  # exact_file | directory_prefix | basename_match | unverified
    note: str | None = None


class ArchitectureComponent(BaseModel):
    """A normalized logical component extracted from an architecture artifact."""

    id: str
    name: str
    group: str | None = None
    description: str | None = None
    source_references: list[SourceReference] = Field(default_factory=list)
    mermaid_node_id: str | None = None
    component_type: str = "component"


class ArchitectureConnection(BaseModel):
    """A directed relationship between two architecture components."""

    id: str
    source_component_id: str
    target_component_id: str
    label: str | None = None
    relationship_type: str = "communicates_with"


class ArchitectureArtifact(BaseModel):
    """Normalized, provenance-tracked architecture representation for a repository."""

    artifact_id: str
    identity: RepositoryIdentity
    requested_commit_sha: str
    provider_name: str
    provider_status: ArchitectureProviderStatus = ArchitectureProviderStatus.AVAILABLE
    provider_commit_sha: str | None = None
    provider_updated_at: str | None = None
    provider_url: str | None = None
    retrieved_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    version_status: VersionVerificationStatus = VersionVerificationStatus.UNKNOWN
    mermaid_source: str | None = None
    explanation: str | None = None
    components: list[ArchitectureComponent] = Field(default_factory=list)
    connections: list[ArchitectureConnection] = Field(default_factory=list)
    source_references: list[SourceReference] = Field(default_factory=list)
    raw_artifact: str | None = None
    raw_format: str | None = None
    limitations: list[str] = Field(default_factory=list)
    from_cache: bool = False


class FetchArchitectureRequest(BaseModel):
    """Request payload for POST /api/repositories/{owner}/{repo}/architecture."""

    provider: str | None = Field(
        default=None,
        description="Optional override: auto | mcp | markdown | disabled",
    )
    force_refresh: bool = Field(
        default=False,
        description="Re-fetch from provider even if an artifact is already persisted",
    )


class ManualArchitectureImportRequest(BaseModel):
    """Request payload for POST /api/repositories/{owner}/{repo}/architecture/import."""

    mermaid_source: str | None = Field(default=None, max_length=500_000)
    explanation: str | None = Field(default=None, max_length=100_000)
    provider_commit_sha: str | None = Field(default=None, max_length=64)
    components: list[ArchitectureComponent] = Field(default_factory=list)
    connections: list[ArchitectureConnection] = Field(default_factory=list)
    source_note: str | None = Field(default=None, max_length=500)
