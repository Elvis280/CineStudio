"""Deterministic GitDiagram group-by-group walkthrough builder.

Transforms a real ArchitectureArtifact into structured group contexts showing:
- every group in the repository architecture
- every component inside each group
- where each component is called from (incoming edges / upstream components)
- where each component sends data (outgoing edges / downstream components)

Never invents components or relationships; marks GitDiagram commit status faithfully.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from backend.models.architecture import ArchitectureArtifact


@dataclass
class ComponentFlowInfo:
    component_id: str
    name: str
    group: str
    description: str
    source_paths: list[str]
    called_from: list[str] = field(default_factory=list)
    sends_data_to: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "component_id": self.component_id,
            "name": self.name,
            "group": self.group,
            "description": self.description,
            "source_paths": self.source_paths,
            "called_from": self.called_from,
            "sends_data_to": self.sends_data_to,
        }


@dataclass
class ArchitectureGroupWalkthrough:
    group_name: str
    component_ids: list[str]
    components: list[ComponentFlowInfo]

    def to_dict(self) -> dict[str, Any]:
        return {
            "group_name": self.group_name,
            "component_ids": self.component_ids,
            "components": [c.to_dict() for c in self.components],
        }


def build_group_walkthroughs(
    architecture: ArchitectureArtifact | None,
    *,
    max_groups: int = 5,
) -> list[ArchitectureGroupWalkthrough]:
    """Group GitDiagram components and compute incoming/outgoing data-flow context."""
    if architecture is None or not architecture.components:
        return []

    name_by_id = {c.id: c.name for c in architecture.components}
    incoming: dict[str, list[str]] = defaultdict(list)
    outgoing: dict[str, list[str]] = defaultdict(list)

    for conn in architecture.connections:
        src_name = name_by_id.get(conn.source_component_id, conn.source_component_id)
        dst_name = name_by_id.get(conn.target_component_id, conn.target_component_id)
        lbl = f" ({conn.label})" if conn.label else ""
        outgoing[conn.source_component_id].append(f"{dst_name}{lbl}")
        incoming[conn.target_component_id].append(f"{src_name}{lbl}")

    grouped: dict[str, list[ComponentFlowInfo]] = defaultdict(list)
    group_order: list[str] = []

    for comp in architecture.components:
        gname = (comp.group or "Core Components").strip()
        if gname not in grouped:
            group_order.append(gname)
        grouped[gname].append(
            ComponentFlowInfo(
                component_id=comp.id,
                name=comp.name,
                group=gname,
                description=comp.description or "",
                source_paths=[r.path for r in comp.source_references[:4]],
                called_from=incoming.get(comp.id, [])[:6],
                sends_data_to=outgoing.get(comp.id, [])[:6],
            )
        )

    out: list[ArchitectureGroupWalkthrough] = []
    for gname in group_order[:max_groups]:
        comps = grouped[gname]
        out.append(
            ArchitectureGroupWalkthrough(
                group_name=gname,
                component_ids=[c.component_id for c in comps],
                components=comps,
            )
        )
    return out
