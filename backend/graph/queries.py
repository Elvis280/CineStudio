"""Query helpers over a repository KnowledgeGraph."""

from __future__ import annotations

from collections import deque
from typing import Any

from backend.graph.serializer import knowledge_graph_to_nx
from backend.models.knowledge_graph import (
    ComponentDetailResponse,
    EdgeType,
    GraphNode,
    KnowledgeGraph,
    NodeType,
)


def get_repository_overview(kg: KnowledgeGraph) -> dict[str, Any]:
    counts: dict[str, int] = {}
    for node in kg.nodes:
        counts[node.node_type.value] = counts.get(node.node_type.value, 0) + 1
    return {
        "graph_id": kg.graph_id,
        "repository": kg.identity.full_name,
        "commit_sha": kg.commit_sha,
        "node_counts": counts,
        "total_nodes": len(kg.nodes),
        "total_edges": len(kg.edges),
        "coverage": kg.coverage.model_dump(),
        "limitations": kg.limitations,
    }


def list_components(kg: KnowledgeGraph) -> list[GraphNode]:
    return [n for n in kg.nodes if n.node_type == NodeType.COMPONENT]


def get_component_detail(kg: KnowledgeGraph, component_id: str) -> ComponentDetailResponse | None:
    target_id = component_id if component_id.startswith("comp:") else f"comp:{component_id}"
    node_map = {n.id: n for n in kg.nodes}
    comp = node_map.get(target_id)
    if comp is None or comp.node_type != NodeType.COMPONENT:
        return None

    source_files: list[str] = []
    connected_components: set[str] = set()

    for edge in kg.edges:
        if edge.target_id == target_id and edge.edge_type == EdgeType.IMPLEMENTS:
            src_node = node_map.get(edge.source_id)
            if src_node and "path" in src_node.properties:
                source_files.append(str(src_node.properties["path"]))
        if edge.source_id == target_id and edge.edge_type == EdgeType.COMMUNICATES_WITH:
            connected_components.add(edge.target_id)
        if edge.target_id == target_id and edge.edge_type == EdgeType.COMMUNICATES_WITH:
            connected_components.add(edge.source_id)

    unverified = list(comp.properties.get("unverified_source_paths") or [])
    notes: list[str] = []
    if unverified:
        notes.append(f"{len(unverified)} source reference(s) could not be verified against indexed files.")

    return ComponentDetailResponse(
        component=comp,
        source_files=sorted(set(source_files)),
        unverified_references=unverified,
        connected_component_ids=sorted(connected_components),
        limitations=notes,
    )


def get_component_subgraph(
    kg: KnowledgeGraph,
    component_id: str,
    *,
    depth: int = 2,
    max_nodes: int = 200,
) -> KnowledgeGraph | None:
    """Return a bounded ego-subgraph centered on a specific architecture component."""
    target_id = component_id if component_id.startswith("comp:") else f"comp:{component_id}"
    node_map = {n.id: n for n in kg.nodes}
    if target_id not in node_map or node_map[target_id].node_type != NodeType.COMPONENT:
        return None

    g = knowledge_graph_to_nx(kg)
    undirected = g.to_undirected(as_view=True)

    visited: set[str] = {target_id}
    queue: deque[tuple[str, int]] = deque([(target_id, 0)])
    safe_depth = max(1, min(depth, 5))
    safe_max = max(1, min(max_nodes, 1000))

    while queue and len(visited) < safe_max:
        current, d = queue.popleft()
        if d >= safe_depth:
            continue
        for neighbor in undirected.neighbors(current):
            if neighbor in visited:
                continue
            # Avoid exploding through the root repository node
            if node_map[neighbor].node_type == NodeType.REPOSITORY and current != target_id:
                continue
            visited.add(neighbor)
            queue.append((neighbor, d + 1))
            if len(visited) >= safe_max:
                break

    sub_nodes = [n for n in kg.nodes if n.id in visited]
    sub_edges = [e for e in kg.edges if e.source_id in visited and e.target_id in visited]

    return KnowledgeGraph(
        graph_id=f"{kg.graph_id}:sub:{target_id}",
        identity=kg.identity,
        commit_sha=kg.commit_sha,
        architecture_artifact_id=kg.architecture_artifact_id,
        coverage=kg.coverage,
        limitations=kg.limitations,
        nodes=sub_nodes,
        edges=sub_edges,
    )


def get_technology_evidence(kg: KnowledgeGraph) -> list[dict[str, Any]]:
    return [
        {
            "id": n.id,
            "name": n.label,
            "properties": n.properties,
            "evidence_classification": n.evidence_classification.value,
            "evidence": [e.model_dump() for e in n.evidence],
        }
        for n in kg.nodes
        if n.node_type == NodeType.TECHNOLOGY
    ]
