"""Bounded component context retrieval, membership validation, and cache fingerprinting (Milestone 11)."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any

from backend.models.architecture import ArchitectureArtifact, ArchitectureComponent
from backend.models.knowledge_graph import KnowledgeGraph


def compute_generation_fingerprint(
    *,
    owner: str,
    repo: str,
    commit_sha: str,
    video_type: str,
    component_id: str | None,
    character_style: str,
    voice: str,
    strict_quality: bool,
) -> str:
    """Deterministic fingerprint for reusing compatible completed overviews or component deep dives."""
    raw = "|".join([
        owner.lower(),
        repo.lower(),
        commit_sha,
        video_type,
        component_id or "",
        character_style,
        voice,
        str(bool(strict_quality)),
    ])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


@dataclass
class ComponentContext:
    component_id: str
    name: str
    group: str | None
    description: str
    source_paths: list[str] = field(default_factory=list)
    validated_source_paths: list[str] = field(default_factory=list)
    incoming_connections: list[dict[str, str]] = field(default_factory=list)
    outgoing_connections: list[dict[str, str]] = field(default_factory=list)
    neighbor_components: list[dict[str, str]] = field(default_factory=list)
    architecture_version_status: str = "unknown"
    provider_name: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "component_id": self.component_id,
            "name": self.name,
            "group": self.group,
            "description": self.description,
            "source_paths": self.source_paths,
            "validated_source_paths": self.validated_source_paths,
            "incoming_connections": self.incoming_connections,
            "outgoing_connections": self.outgoing_connections,
            "neighbor_components": self.neighbor_components,
            "architecture_version_status": self.architecture_version_status,
            "provider_name": self.provider_name,
        }


def find_component(architecture: ArchitectureArtifact | None, component_id: str) -> ArchitectureComponent | None:
    if architecture is None or not component_id:
        return None
    for c in architecture.components:
        if c.id == component_id:
            return c
    return None


def build_component_context(
    architecture: ArchitectureArtifact,
    component_id: str,
    kg: KnowledgeGraph | None = None,
) -> ComponentContext:
    """Validate component membership and extract a bounded 1-hop context subgraph."""
    comp = find_component(architecture, component_id)
    if comp is None:
        raise ValueError(
            f"Component '{component_id}' does not belong to the active architecture artifact "
            f"for {architecture.identity.owner}/{architecture.identity.repo}@{architecture.requested_commit_sha}."
        )

    by_id = {c.id: c for c in architecture.components}
    incoming: list[dict[str, str]] = []
    outgoing: list[dict[str, str]] = []
    neighbor_ids: set[str] = set()

    for conn in architecture.connections:
        if conn.target_component_id == component_id:
            src_c = by_id.get(conn.source_component_id)
            incoming.append({
                "from_id": conn.source_component_id,
                "from_name": src_c.name if src_c else conn.source_component_id,
                "label": conn.label or conn.relationship_type,
            })
            neighbor_ids.add(conn.source_component_id)
        elif conn.source_component_id == component_id:
            dst_c = by_id.get(conn.target_component_id)
            outgoing.append({
                "to_id": conn.target_component_id,
                "to_name": dst_c.name if dst_c else conn.target_component_id,
                "label": conn.label or conn.relationship_type,
            })
            neighbor_ids.add(conn.target_component_id)

    neighbors = [
        {
            "id": nid,
            "name": by_id[nid].name if nid in by_id else nid,
            "group": (by_id[nid].group or "") if nid in by_id else "",
        }
        for nid in sorted(neighbor_ids)[:12]
    ]
    all_paths = [sr.path for sr in comp.source_references if sr.path]
    validated_paths = [sr.path for sr in comp.source_references if sr.path and sr.validated]

    return ComponentContext(
        component_id=comp.id,
        name=comp.name,
        group=comp.group,
        description=comp.description or "",
        source_paths=list(dict.fromkeys(all_paths)),
        validated_source_paths=list(dict.fromkeys(validated_paths)),
        incoming_connections=incoming[:12],
        outgoing_connections=outgoing[:12],
        neighbor_components=neighbors,
        architecture_version_status=architecture.version_status.value,
        provider_name=architecture.provider_name,
    )
