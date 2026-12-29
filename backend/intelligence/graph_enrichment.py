"""Incremental AST & screenshot enrichment for the persistent KnowledgeGraph (Milestone 8)."""

from __future__ import annotations

from backend.intelligence.source_excerpts import SourceExcerpt, extract_python_symbols
from backend.models.application import ScreenshotArtifact
from backend.models.knowledge_graph import (
    EdgeType,
    GraphEdge,
    GraphEvidence,
    GraphEvidenceClassification,
    GraphNode,
    KnowledgeGraph,
    NodeType,
)


def _sym_node_type(kind: str) -> NodeType:
    if kind == "class":
        return NodeType.CLASS
    if kind == "route":
        return NodeType.ENDPOINT
    return NodeType.FUNCTION


def enrich_graph_with_source_excerpt(
    kg: KnowledgeGraph,
    excerpt: SourceExcerpt,
    *,
    full_source: str | None = None,
) -> dict[str, int]:
    """Incrementally add directly-observed evidence excerpt & Python symbol nodes to a KnowledgeGraph."""
    existing_nodes = {n.id for n in kg.nodes}
    existing_edges = {e.id for e in kg.edges}
    added_nodes = 0
    added_edges = 0

    file_node_id = f"file:{excerpt.file_path}"
    if file_node_id not in existing_nodes:
        kg.nodes.append(
            GraphNode(
                id=file_node_id,
                node_type=NodeType.FILE,
                label=excerpt.file_path,
                evidence_classification=GraphEvidenceClassification.DIRECTLY_OBSERVED,
                evidence=[
                    GraphEvidence(
                        source=excerpt.file_path,
                        detail=f"Pinned at {excerpt.commit_sha}",
                        classification=GraphEvidenceClassification.DIRECTLY_OBSERVED,
                        source_path=excerpt.file_path,
                    )
                ],
                properties={"path": excerpt.file_path, "commit_sha": excerpt.commit_sha},
            )
        )
        existing_nodes.add(file_node_id)
        added_nodes += 1

    ev_node_id = excerpt.evidence_id
    if ev_node_id not in existing_nodes:
        kg.nodes.append(
            GraphNode(
                id=ev_node_id,
                node_type=NodeType.VISUAL_ASSET,
                label=f"{excerpt.file_path}:{excerpt.start_line}-{excerpt.end_line}",
                evidence_classification=GraphEvidenceClassification.DIRECTLY_OBSERVED,
                evidence=[
                    GraphEvidence(
                        source=excerpt.file_path,
                        detail=f"sha256:{excerpt.content_hash}",
                        classification=GraphEvidenceClassification.DIRECTLY_OBSERVED,
                        source_path=excerpt.file_path,
                    )
                ],
                properties={
                    "kind": "source_excerpt",
                    "start_line": excerpt.start_line,
                    "end_line": excerpt.end_line,
                    "symbols": excerpt.symbols,
                    "commit_sha": excerpt.commit_sha,
                },
            )
        )
        existing_nodes.add(ev_node_id)
        added_nodes += 1

    ref_edge_id = f"edge:excerpt:{file_node_id}->{ev_node_id}"
    if ref_edge_id not in existing_edges:
        kg.edges.append(
            GraphEdge(
                id=ref_edge_id,
                source_id=file_node_id,
                target_id=ev_node_id,
                edge_type=EdgeType.REFERENCES,
                evidence_classification=GraphEvidenceClassification.DIRECTLY_OBSERVED,
                evidence=[
                    GraphEvidence(
                        source=excerpt.file_path,
                        detail="Verified commit-pinned excerpt slice",
                        classification=GraphEvidenceClassification.DIRECTLY_OBSERVED,
                        source_path=excerpt.file_path,
                    )
                ],
            )
        )
        existing_edges.add(ref_edge_id)
        added_edges += 1

    parse_target = full_source or excerpt.content
    if excerpt.language == "python":
        for sym in extract_python_symbols(parse_target)[:12]:
            sym_id = f"sym:{excerpt.file_path}:{sym.parent + '.' if sym.parent else ''}{sym.name}"
            if sym_id in existing_nodes:
                continue
            kg.nodes.append(
                GraphNode(
                    id=sym_id,
                    node_type=_sym_node_type(sym.kind),
                    label=f"{sym.kind}: {sym.name}",
                    evidence_classification=GraphEvidenceClassification.DIRECTLY_OBSERVED,
                    evidence=[
                        GraphEvidence(
                            source=excerpt.file_path,
                            detail=f"Python AST lines {sym.line_start}-{sym.line_end}",
                            classification=GraphEvidenceClassification.DIRECTLY_OBSERVED,
                            source_path=excerpt.file_path,
                        )
                    ],
                    properties={
                        "symbol_kind": sym.kind,
                        "line_start": sym.line_start,
                        "line_end": sym.line_end,
                        "parent": sym.parent,
                    },
                )
            )
            existing_nodes.add(sym_id)
            added_nodes += 1
            e_id = f"edge:ast:{file_node_id}->{sym_id}"
            if e_id not in existing_edges:
                kg.edges.append(
                    GraphEdge(
                        id=e_id,
                        source_id=file_node_id,
                        target_id=sym_id,
                        edge_type=EdgeType.CONTAINS,
                        evidence_classification=GraphEvidenceClassification.DIRECTLY_OBSERVED,
                        evidence=[
                            GraphEvidence(
                                source=excerpt.file_path,
                                detail="Python AST parse (no code executed)",
                                classification=GraphEvidenceClassification.DIRECTLY_OBSERVED,
                                source_path=excerpt.file_path,
                            )
                        ],
                    )
                )
                existing_edges.add(e_id)
                added_edges += 1

    return {"added_nodes": added_nodes, "added_edges": added_edges}


def enrich_graph_with_screenshot(kg: KnowledgeGraph, artifact: ScreenshotArtifact) -> dict[str, int]:
    """Attach validated screenshot and region evidence nodes without inferring backend behavior."""
    existing_nodes = {n.id for n in kg.nodes}
    existing_edges = {e.id for e in kg.edges}
    added_nodes = 0
    added_edges = 0

    shot_id = artifact.artifact_id
    if shot_id not in existing_nodes:
        kg.nodes.append(
            GraphNode(
                id=shot_id,
                node_type=NodeType.VISUAL_ASSET,
                label=f"Screenshot: {artifact.page_title or artifact.original_url}",
                evidence_classification=GraphEvidenceClassification.DIRECTLY_OBSERVED,
                evidence=[
                    GraphEvidence(
                        source=artifact.final_url or artifact.original_url,
                        detail=f"Playwright capture; deployment_version_status={artifact.deployment_version_status.value}",
                        classification=GraphEvidenceClassification.DIRECTLY_OBSERVED,
                    )
                ],
                properties={
                    "kind": "screenshot_artifact",
                    "url": artifact.final_url or artifact.original_url,
                    "deployment_version_status": artifact.deployment_version_status.value,
                    "region_count": len(artifact.regions),
                },
            )
        )
        existing_nodes.add(shot_id)
        added_nodes += 1

    for reg in artifact.regions[:8]:
        reg_id = f"{shot_id}:{reg.region_id}"
        if reg_id not in existing_nodes:
            kg.nodes.append(
                GraphNode(
                    id=reg_id,
                    node_type=NodeType.VISUAL_ASSET,
                    label=f"UI {reg.kind}: {reg.label}",
                    evidence_classification=GraphEvidenceClassification.DIRECTLY_OBSERVED,
                    evidence=[
                        GraphEvidence(
                            source=artifact.final_url or artifact.original_url,
                            detail=f"norm=({reg.norm_x},{reg.norm_y},{reg.norm_width},{reg.norm_height})",
                            classification=GraphEvidenceClassification.DIRECTLY_OBSERVED,
                        )
                    ],
                    properties={"kind": "screenshot_region", "region_kind": reg.kind},
                )
            )
            existing_nodes.add(reg_id)
            added_nodes += 1
        e_id = f"edge:shot:{shot_id}->{reg_id}"
        if e_id not in existing_edges:
            kg.edges.append(
                GraphEdge(
                    id=e_id,
                    source_id=shot_id,
                    target_id=reg_id,
                    edge_type=EdgeType.CONTAINS,
                    evidence_classification=GraphEvidenceClassification.DIRECTLY_OBSERVED,
                    evidence=[
                        GraphEvidence(
                            source=artifact.final_url or artifact.original_url,
                            detail="Visible DOM region bounding box",
                            classification=GraphEvidenceClassification.DIRECTLY_OBSERVED,
                        )
                    ],
                )
            )
            existing_edges.add(e_id)
            added_edges += 1

    return {"added_nodes": added_nodes, "added_edges": added_edges}
