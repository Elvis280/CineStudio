"""Pydantic schemas for the persistent, evidence-backed repository knowledge graph."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field

from backend.models.architecture import (
    ArchitectureProviderStatus,
    VersionVerificationStatus,
)
from backend.models.repository import RepositoryIdentity


class NodeType(str, Enum):
    """Supported node types (extensible for future milestones)."""

    REPOSITORY = "repository"
    COMPONENT = "component"
    DIRECTORY = "directory"
    FILE = "file"
    TECHNOLOGY = "technology"
    EXTERNAL_SERVICE = "external_service"

    # Reserved for future milestones (not extracted in Milestone 2)
    FUNCTION = "function"
    CLASS = "class"
    ENDPOINT = "endpoint"
    MODULE = "module"
    TYPE = "type"
    USER_FLOW = "user_flow"
    VISUAL_ASSET = "visual_asset"


class EdgeType(str, Enum):
    """Supported directed relationship types."""

    CONTAINS = "contains"
    IMPLEMENTS = "implements"
    DEPENDS_ON = "depends_on"
    COMMUNICATES_WITH = "communicates_with"
    DECLARES_DEPENDENCY = "declares_dependency"
    USES_TECHNOLOGY = "uses_technology"
    CONFIGURED_WITH = "configured_with"
    REFERENCES = "references"
    CALLS = "calls"
    IMPORTS = "imports"
    EXPORTS = "exports"
    DEFINES = "defines"
    INHERITS = "inherits"
    DECORATED_BY = "decorated_by"
    HANDLES_ROUTE = "handles_route"


class GraphEvidenceClassification(str, Enum):
    """Provenance classification for graph nodes and edges."""

    DIRECTLY_OBSERVED = "directly_observed"
    DECLARED = "declared"
    STATICALLY_RESOLVED = "statically_resolved"
    PROVIDER_INFERRED = "provider_inferred"
    USER_IMPORTED = "user_imported"
    UNRESOLVED = "unresolved"


class GraphEvidence(BaseModel):
    """Supporting provenance attached to a graph node or edge."""

    source: str
    detail: str
    classification: GraphEvidenceClassification
    source_path: str | None = None
    provider_name: str | None = None
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)


class GraphNode(BaseModel):
    """A node in the repository knowledge graph with a stable deterministic ID."""

    id: str
    node_type: NodeType
    label: str
    properties: dict[str, Any] = Field(default_factory=dict)
    evidence_classification: GraphEvidenceClassification = GraphEvidenceClassification.DIRECTLY_OBSERVED
    evidence: list[GraphEvidence] = Field(default_factory=list)


class GraphEdge(BaseModel):
    """A directed, provenance-tracked edge in the repository knowledge graph."""

    id: str
    source_id: str
    target_id: str
    edge_type: EdgeType
    label: str | None = None
    properties: dict[str, Any] = Field(default_factory=dict)
    evidence_classification: GraphEvidenceClassification = GraphEvidenceClassification.DIRECTLY_OBSERVED
    evidence: list[GraphEvidence] = Field(default_factory=list)


class AnalysisCoverage(BaseModel):
    """Reports what inputs and limits shaped this knowledge graph."""

    repository_indexing_status: str
    tree_truncated: bool = False
    architecture_available: bool = False
    architecture_provider: str | None = None
    architecture_provider_status: ArchitectureProviderStatus | None = None
    architecture_version_status: VersionVerificationStatus = VersionVerificationStatus.UNKNOWN
    files_indexed: int = 0
    files_included_in_graph: int = 0
    directories_included_in_graph: int = 0
    technologies_included: int = 0
    components_included: int = 0
    validated_source_references: int = 0
    unverified_source_references: int = 0
    graph_truncated: bool = False
    max_nodes_limit: int = 5_000
    max_edges_limit: int = 15_000
    semantic: dict[str, Any] = Field(default_factory=dict)


class KnowledgeGraph(BaseModel):
    """Complete serialized repository knowledge graph."""

    graph_id: str
    identity: RepositoryIdentity
    commit_sha: str
    architecture_artifact_id: str | None = None
    generated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    coverage: AnalysisCoverage
    limitations: list[str] = Field(default_factory=list)
    nodes: list[GraphNode] = Field(default_factory=list)
    edges: list[GraphEdge] = Field(default_factory=list)


class PaginatedGraphResponse(BaseModel):
    """Bounded/paginated view over a persisted knowledge graph."""

    graph_id: str
    identity: RepositoryIdentity
    commit_sha: str
    architecture_artifact_id: str | None = None
    coverage: AnalysisCoverage
    limitations: list[str] = Field(default_factory=list)
    total_nodes: int
    total_edges: int
    offset: int
    limit: int
    nodes: list[GraphNode]
    edges: list[GraphEdge]


class ComponentDetailResponse(BaseModel):
    """Component node detail with validated and unverified source files."""

    component: GraphNode
    source_files: list[str] = Field(default_factory=list)
    unverified_references: list[str] = Field(default_factory=list)
    connected_component_ids: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
