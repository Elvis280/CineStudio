"""Structural validation for KnowledgeGraph instances."""

from __future__ import annotations

from backend.models.knowledge_graph import KnowledgeGraph


def validate_knowledge_graph(kg: KnowledgeGraph) -> list[str]:
    """Return a list of structural integrity issues (empty list means valid)."""
    issues: list[str] = []
    node_ids: set[str] = set()
    for node in kg.nodes:
        if node.id in node_ids:
            issues.append(f"Duplicate node ID: {node.id}")
        node_ids.add(node.id)

    edge_ids: set[str] = set()
    for edge in kg.edges:
        if edge.id in edge_ids:
            issues.append(f"Duplicate edge ID: {edge.id}")
        edge_ids.add(edge.id)
        if edge.source_id not in node_ids:
            issues.append(f"Edge {edge.id} references missing source node: {edge.source_id}")
        if edge.target_id not in node_ids:
            issues.append(f"Edge {edge.id} references missing target node: {edge.target_id}")
        if not edge.evidence:
            issues.append(f"Edge {edge.id} is missing provenance evidence.")

    return issues
