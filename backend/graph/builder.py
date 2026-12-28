"""Deterministic NetworkX MultiDiGraph builder for repository knowledge graphs."""

from __future__ import annotations

import hashlib
from pathlib import PurePosixPath
from typing import Any

import networkx as nx

from backend.config import Settings
from backend.graph.serializer import nx_to_knowledge_graph
from backend.models.architecture import (
    ArchitectureArtifact,
    ArchitectureProviderStatus,
    VersionVerificationStatus,
)
from backend.models.knowledge_graph import (
    AnalysisCoverage,
    EdgeType,
    GraphEvidence,
    GraphEvidenceClassification,
    GraphNode,
    KnowledgeGraph,
    NodeType,
)
from backend.models.repository import EvidenceClassification, RepositoryProfile


def repo_node_id(owner: str, repo: str) -> str:
    return f"repo:{owner.lower()}/{repo.lower()}"


def dir_node_id(path: str) -> str:
    return f"dir:{path.strip('/').lower()}"


def file_node_id(path: str) -> str:
    return f"file:{path.strip('/').lower()}"


def tech_node_id(name: str, category: str) -> str:
    slug = "".join(ch if ch.isalnum() else "_" for ch in name.lower()).strip("_")
    cat_slug = "".join(ch if ch.isalnum() else "_" for ch in category.lower()).strip("_")
    return f"tech:{cat_slug}:{slug}"


def component_node_id(component_id: str) -> str:
    return component_id if component_id.startswith("comp:") else f"comp:{component_id}"


def make_edge_id(source_id: str, target_id: str, edge_type: EdgeType, label: str | None = None) -> str:
    raw = f"{source_id}|{target_id}|{edge_type.value}|{(label or '').strip().lower()}"
    return f"edge:{hashlib.sha1(raw.encode('utf-8')).hexdigest()[:14]}"


class KnowledgeGraphBuilder:
    """Builds a bounded, provenance-preserving NetworkX MultiDiGraph."""

    def __init__(self, settings: Settings) -> None:
        self._max_nodes = settings.max_graph_nodes
        self._max_edges = settings.max_graph_edges

    def build(
        self,
        profile: RepositoryProfile,
        architecture: ArchitectureArtifact | None = None,
    ) -> KnowledgeGraph:
        g = nx.MultiDiGraph()
        limitations = list(profile.limitations)
        truncated = False

        def add_node(
            node_id: str,
            node_type: NodeType,
            label: str,
            *,
            classification: GraphEvidenceClassification,
            properties: dict[str, Any] | None = None,
            evidence: list[GraphEvidence] | None = None,
        ) -> bool:
            nonlocal truncated
            if g.has_node(node_id):
                # Merge evidence without overwriting a stronger provenance classification
                existing = g.nodes[node_id]
                if evidence:
                    existing_ev: list[GraphEvidence] = existing["evidence"]
                    existing_keys = {(e.source, e.detail, e.source_path) for e in existing_ev}
                    for ev in evidence:
                        k = (ev.source, ev.detail, ev.source_path)
                        if k not in existing_keys:
                            existing_ev.append(ev)
                            existing_keys.add(k)
                return True
            if g.number_of_nodes() >= self._max_nodes:
                truncated = True
                return False
            g.add_node(
                node_id,
                id=node_id,
                node_type=node_type,
                label=label,
                properties=dict(properties or {}),
                evidence_classification=classification,
                evidence=list(evidence or []),
            )
            return True

        def add_edge(
            source_id: str,
            target_id: str,
            edge_type: EdgeType,
            *,
            classification: GraphEvidenceClassification,
            label: str | None = None,
            properties: dict[str, Any] | None = None,
            evidence: list[GraphEvidence] | None = None,
        ) -> bool:
            nonlocal truncated
            if not (g.has_node(source_id) and g.has_node(target_id)):
                return False
            edge_id = make_edge_id(source_id, target_id, edge_type, label)
            if g.has_edge(source_id, target_id, key=edge_id):
                return True
            if g.number_of_edges() >= self._max_edges:
                truncated = True
                return False
            g.add_edge(
                source_id,
                target_id,
                key=edge_id,
                id=edge_id,
                source_id=source_id,
                target_id=target_id,
                edge_type=edge_type,
                label=label,
                properties=dict(properties or {}),
                evidence_classification=classification,
                evidence=list(evidence or []),
            )
            return True

        # 1. Root repository node
        r_id = repo_node_id(profile.identity.owner, profile.identity.repo)
        add_node(
            r_id,
            NodeType.REPOSITORY,
            profile.identity.full_name,
            classification=GraphEvidenceClassification.DIRECTLY_OBSERVED,
            properties={
                "canonical_url": profile.identity.canonical_url,
                "commit_sha": profile.commit_sha,
                "default_branch": profile.metadata.default_branch,
                "description": profile.description,
                "primary_language": profile.metadata.primary_language,
                "homepage_url": profile.metadata.homepage_url,
            },
            evidence=[
                GraphEvidence(
                    source="github_api",
                    detail=f"Repository metadata fetched at commit {profile.commit_sha}",
                    classification=GraphEvidenceClassification.DIRECTLY_OBSERVED,
                    confidence=1.0,
                )
            ],
        )

        # 2. Directories & included files (prioritize manifests, configs, READMEs, entrypoints)
        included_files = [f for f in profile.files if f.included]
        included_files.sort(
            key=lambda f: (
                0 if (f.is_manifest or f.is_config or f.is_readme or f.is_entrypoint) else 1,
                len(PurePosixPath(f.path).parts),
                f.path,
            )
        )

        dirs_added = 0
        files_added = 0
        file_id_by_path: dict[str, str] = {}
        dir_id_by_path: dict[str, str] = {}

        for repo_file in included_files:
            parts = PurePosixPath(repo_file.path).parts
            parent_id = r_id

            # Ensure parent directory chain exists
            for idx in range(1, len(parts)):
                d_path = "/".join(parts[:idx])
                d_id = dir_node_id(d_path)
                if not g.has_node(d_id):
                    if add_node(
                        d_id,
                        NodeType.DIRECTORY,
                        parts[idx - 1],
                        classification=GraphEvidenceClassification.DIRECTLY_OBSERVED,
                        properties={"path": d_path},
                        evidence=[
                            GraphEvidence(
                                source="github_tree",
                                detail=f"Directory inferred from indexed path '{repo_file.path}'",
                                classification=GraphEvidenceClassification.DIRECTLY_OBSERVED,
                                source_path=d_path,
                            )
                        ],
                    ):
                        dirs_added += 1
                        dir_id_by_path[d_path] = d_id
                        add_edge(
                            parent_id,
                            d_id,
                            EdgeType.CONTAINS,
                            classification=GraphEvidenceClassification.DIRECTLY_OBSERVED,
                            evidence=[
                                GraphEvidence(
                                    source="github_tree",
                                    detail=f"Repository structure contains '{d_path}'",
                                    classification=GraphEvidenceClassification.DIRECTLY_OBSERVED,
                                    source_path=d_path,
                                )
                            ],
                        )
                if g.has_node(d_id):
                    parent_id = d_id

            f_id = file_node_id(repo_file.path)
            if add_node(
                f_id,
                NodeType.FILE,
                parts[-1],
                classification=GraphEvidenceClassification.DIRECTLY_OBSERVED,
                properties={
                    "path": repo_file.path,
                    "size": repo_file.size,
                    "extension": repo_file.extension,
                    "is_manifest": repo_file.is_manifest,
                    "is_config": repo_file.is_config,
                    "is_readme": repo_file.is_readme,
                    "is_entrypoint": repo_file.is_entrypoint,
                },
                evidence=[
                    GraphEvidence(
                        source="github_tree",
                        detail=f"Blob indexed at commit {profile.commit_sha}",
                        classification=GraphEvidenceClassification.DIRECTLY_OBSERVED,
                        source_path=repo_file.path,
                    )
                ],
            ):
                files_added += 1
                file_id_by_path[repo_file.path] = f_id
                add_edge(
                    parent_id,
                    f_id,
                    EdgeType.CONTAINS,
                    classification=GraphEvidenceClassification.DIRECTLY_OBSERVED,
                    evidence=[
                        GraphEvidence(
                            source="github_tree",
                            detail=f"Contains file '{repo_file.path}'",
                            classification=GraphEvidenceClassification.DIRECTLY_OBSERVED,
                            source_path=repo_file.path,
                        )
                    ],
                )

        # 3. Detected technologies and provenance edges
        techs_added = 0
        for tech in profile.technologies:
            t_id = tech_node_id(tech.name, tech.category)
            ev_class = _map_tech_evidence(tech.evidence_classification)
            ev = GraphEvidence(
                source=tech.source_file,
                detail=tech.evidence,
                classification=ev_class,
                source_path=None if tech.source_file.startswith("github:") else tech.source_file,
                confidence=tech.confidence,
            )
            if add_node(
                t_id,
                NodeType.TECHNOLOGY,
                tech.name,
                classification=ev_class,
                properties={
                    "category": tech.category,
                    "version": tech.version,
                    "context": tech.context.value,
                    "evidence_classification": tech.evidence_classification.value,
                },
                evidence=[ev],
            ):
                techs_added += 1
                edge_type = (
                    EdgeType.USES_TECHNOLOGY
                    if tech.evidence_classification == EvidenceClassification.CONFIRMED_USAGE
                    else EdgeType.CONFIGURED_WITH
                    if tech.evidence_classification == EvidenceClassification.CONFIGURED_INFRASTRUCTURE
                    else EdgeType.DECLARES_DEPENDENCY
                )
                add_edge(
                    r_id,
                    t_id,
                    edge_type,
                    classification=ev_class,
                    label=tech.context.value,
                    properties={"version": tech.version, "context": tech.context.value},
                    evidence=[ev],
                )
                # Link manifest/config file node to the technology node when present
                src_file_id = file_id_by_path.get(tech.source_file)
                if src_file_id:
                    add_edge(
                        src_file_id,
                        t_id,
                        EdgeType.REFERENCES,
                        classification=ev_class,
                        evidence=[ev],
                    )

        # 4. Optional ArchitectureArtifact components, connections, and validated source refs
        arch_available = (
            architecture is not None
            and architecture.provider_status
            in {ArchitectureProviderStatus.AVAILABLE, ArchitectureProviderStatus.MANUAL_IMPORT}
        )
        components_added = 0
        validated_refs = 0
        unverified_refs = 0

        if arch_available and architecture is not None:
            limitations.extend(architecture.limitations)
            arch_ev_class = (
                GraphEvidenceClassification.USER_IMPORTED
                if architecture.provider_status == ArchitectureProviderStatus.MANUAL_IMPORT
                else GraphEvidenceClassification.PROVIDER_INFERRED
            )

            for comp in architecture.components:
                c_id = component_node_id(comp.id)
                comp_ev = GraphEvidence(
                    source=architecture.provider_name,
                    detail=f"Architecture component '{comp.name}' from {architecture.provider_name}",
                    classification=arch_ev_class,
                    provider_name=architecture.provider_name,
                    confidence=0.9 if arch_ev_class == GraphEvidenceClassification.USER_IMPORTED else 0.75,
                )
                if add_node(
                    c_id,
                    NodeType.COMPONENT,
                    comp.name,
                    classification=arch_ev_class,
                    properties={
                        "group": comp.group,
                        "description": comp.description,
                        "provider_name": architecture.provider_name,
                        "version_status": architecture.version_status.value,
                        "mermaid_node_id": comp.mermaid_node_id,
                        "unverified_source_paths": [
                            r.path for r in comp.source_references if not r.validated
                        ],
                    },
                    evidence=[comp_ev],
                ):
                    components_added += 1
                    add_edge(
                        r_id,
                        c_id,
                        EdgeType.CONTAINS,
                        classification=arch_ev_class,
                        evidence=[comp_ev],
                    )

                for ref in comp.source_references:
                    if ref.validated:
                        validated_refs += 1
                        target_id = file_id_by_path.get(ref.path) or dir_id_by_path.get(ref.path)
                        if target_id:
                            add_edge(
                                target_id,
                                c_id,
                                EdgeType.IMPLEMENTS,
                                classification=arch_ev_class,
                                label=ref.match_type,
                                evidence=[
                                    GraphEvidence(
                                        source=architecture.provider_name,
                                        detail=f"Component reference '{ref.path}' validated as {ref.match_type}",
                                        classification=arch_ev_class,
                                        source_path=ref.path,
                                        provider_name=architecture.provider_name,
                                        confidence=0.85,
                                    )
                                ],
                            )
                    else:
                        unverified_refs += 1

            for conn in architecture.connections:
                src_id = component_node_id(conn.source_component_id)
                tgt_id = component_node_id(conn.target_component_id)
                # Ensure endpoints exist only if already declared as components (do not invent)
                if not (g.has_node(src_id) and g.has_node(tgt_id)):
                    continue
                add_edge(
                    src_id,
                    tgt_id,
                    EdgeType.COMMUNICATES_WITH,
                    classification=arch_ev_class,
                    label=conn.label,
                    properties={"provider_name": architecture.provider_name},
                    evidence=[
                        GraphEvidence(
                            source=architecture.provider_name,
                            detail=f"Architecture connection: {conn.label or 'communicates_with'}",
                            classification=arch_ev_class,
                            provider_name=architecture.provider_name,
                            confidence=0.75 if arch_ev_class == GraphEvidenceClassification.PROVIDER_INFERRED else 0.9,
                        )
                    ],
                )
        else:
            limitations.append(
                "Knowledge graph built without an architecture diagram artifact; "
                "no architecture components were invented."
            )

        if truncated:
            limitations.append(
                f"Knowledge graph hit configured bounds "
                f"(MAX_GRAPH_NODES={self._max_nodes}, MAX_GRAPH_EDGES={self._max_edges})."
            )

        coverage = AnalysisCoverage(
            repository_indexing_status=profile.status.value,
            tree_truncated=profile.tree_truncated,
            architecture_available=arch_available,
            architecture_provider=architecture.provider_name if architecture else None,
            architecture_provider_status=architecture.provider_status if architecture else None,
            architecture_version_status=(
                architecture.version_status if architecture else VersionVerificationStatus.UNKNOWN
            ),
            files_indexed=len(profile.files),
            files_included_in_graph=files_added,
            directories_included_in_graph=dirs_added,
            technologies_included=techs_added,
            components_included=components_added,
            validated_source_references=validated_refs,
            unverified_source_references=unverified_refs,
            graph_truncated=truncated,
            max_nodes_limit=self._max_nodes,
            max_edges_limit=self._max_edges,
        )

        arch_id = architecture.artifact_id if architecture else None
        graph_id = _make_graph_id(profile.identity.full_name, profile.commit_sha, arch_id)

        return nx_to_knowledge_graph(
            g,
            graph_id=graph_id,
            identity=profile.identity,
            commit_sha=profile.commit_sha,
            architecture_artifact_id=arch_id,
            coverage=coverage,
            limitations=list(dict.fromkeys(limitations)),
        )


def _map_tech_evidence(classification: EvidenceClassification) -> GraphEvidenceClassification:
    if classification == EvidenceClassification.CONFIRMED_USAGE:
        return GraphEvidenceClassification.DIRECTLY_OBSERVED
    if classification == EvidenceClassification.DETECTED_LANGUAGE:
        return GraphEvidenceClassification.DIRECTLY_OBSERVED
    return GraphEvidenceClassification.DECLARED


def _make_graph_id(full_name: str, commit_sha: str, arch_id: str | None) -> str:
    raw = f"{full_name.lower()}|{commit_sha}|{arch_id or 'none'}"
    digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]
    return f"graph:{full_name.lower()}:{commit_sha[:12]}:{digest}"
