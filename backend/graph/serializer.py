"""Serialization helpers between NetworkX MultiDiGraph and Pydantic KnowledgeGraph."""

from __future__ import annotations

import networkx as nx

from backend.models.knowledge_graph import (
    AnalysisCoverage,
    GraphEdge,
    GraphNode,
    KnowledgeGraph,
    PaginatedGraphResponse,
)
from backend.models.repository import RepositoryIdentity


def nx_to_knowledge_graph(
    graph: nx.MultiDiGraph,
    *,
    graph_id: str,
    identity: RepositoryIdentity,
    commit_sha: str,
    architecture_artifact_id: str | None,
    coverage: AnalysisCoverage,
    limitations: list[str],
) -> KnowledgeGraph:
    """Convert a NetworkX MultiDiGraph to a deterministically ordered KnowledgeGraph."""
    nodes = [
        GraphNode(
            id=attrs["id"],
            node_type=attrs["node_type"],
            label=attrs["label"],
            properties=attrs.get("properties", {}),
            evidence_classification=attrs["evidence_classification"],
            evidence=attrs.get("evidence", []),
        )
        for _, attrs in sorted(graph.nodes(data=True), key=lambda item: item[0])
    ]

    edges = [
        GraphEdge(
            id=attrs["id"],
            source_id=attrs["source_id"],
            target_id=attrs["target_id"],
            edge_type=attrs["edge_type"],
            label=attrs.get("label"),
            properties=attrs.get("properties", {}),
            evidence_classification=attrs["evidence_classification"],
            evidence=attrs.get("evidence", []),
        )
        for _, _, _, attrs in sorted(
            graph.edges(keys=True, data=True),
            key=lambda item: item[3]["id"],
        )
    ]

    return KnowledgeGraph(
        graph_id=graph_id,
        identity=identity,
        commit_sha=commit_sha,
        architecture_artifact_id=architecture_artifact_id,
        coverage=coverage,
        limitations=limitations,
        nodes=nodes,
        edges=edges,
    )


def knowledge_graph_to_nx(kg: KnowledgeGraph) -> nx.MultiDiGraph:
    """Hydrate a NetworkX MultiDiGraph from a persisted KnowledgeGraph."""
    g = nx.MultiDiGraph()
    for node in kg.nodes:
        g.add_node(node.id, **node.model_dump())
    for edge in kg.edges:
        g.add_edge(edge.source_id, edge.target_id, key=edge.id, **edge.model_dump())
    return g


def paginate_graph(
    kg: KnowledgeGraph,
    *,
    offset: int = 0,
    limit: int = 200,
) -> PaginatedGraphResponse:
    """Return a bounded slice of nodes and their incident edges."""
    safe_offset = max(0, offset)
    safe_limit = max(1, min(limit, 1000))
    page_nodes = kg.nodes[safe_offset : safe_offset + safe_limit]
    node_ids = {n.id for n in page_nodes}
    page_edges = [
        e for e in kg.edges if e.source_id in node_ids or e.target_id in node_ids
    ][: safe_limit * 3]

    return PaginatedGraphResponse(
        graph_id=kg.graph_id,
        identity=kg.identity,
        commit_sha=kg.commit_sha,
        architecture_artifact_id=kg.architecture_artifact_id,
        coverage=kg.coverage,
        limitations=kg.limitations,
        total_nodes=len(kg.nodes),
        total_edges=len(kg.edges),
        offset=safe_offset,
        limit=safe_limit,
        nodes=page_nodes,
        edges=page_edges,
    )
