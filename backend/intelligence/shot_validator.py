"""Strict validator for shot-based visual plans (Visual Direction Contract).

Catches CRITICAL defects BEFORE rendering:
- Internal director instructions leaking into viewer-facing text ("Show a...", "Highlight...", "Draw a...").
- Broken directed-graph topology (edge referencing non-existent node ID).
- Broken animation targets (event referencing unknown node/edge/object ID).
- Unsupported layouts or actions.
- Invalid shot time bounds.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from backend.models.shots import ChapterShotPlan, ShotLayout, VisualShot


# Keep the vocabulary in sync with renderer SceneTemplateRegistry.js.
# Both runtimes exercise tests/fixtures/placeholder_labels.json.
_PLACEHOLDER_RE = re.compile(
    r"^\s*(?:problem|solution|tbd|todo|placeholder|lorem ipsum|step\s*\d+|title|content|example)\s*$",
    re.I,
)


def is_placeholder_label(text: str | None) -> bool:
    """Reject literal placeholders; callers own minimum length rules."""
    return not text or not text.strip() or bool(_PLACEHOLDER_RE.fullmatch(text))


# Imperative director prose that must NEVER appear as visible on-screen text
_DIRECTOR_PROSE_RE = re.compile(
    r"^\s*(?:"
    r"show\s+(?:a|an|the|how)\b|"
    r"highlight\s+(?:a|an|the|backward|forward|each|all)\b|"
    r"draw\s+(?:a|an|the)\b|"
    r"animate\s+(?:a|an|the)\b|"
    r"display\s+(?:a|an|the)\b|"
    r"contrast\s+[a-z]+\s+with\b|"
    r"zoom\s+in(?:to)?\s+(?:on|the)\b|"
    r"point\s+(?:to|at)\b|"
    r"side[- ]by[- ]side\s+|"
    r"pan\s+(?:to|across|over)\b|"
    r"cut\s+to\b|"
    r"fade\s+in\b|"
    r"reveal\s+(?:a|an|the)\b"
    r")",
    re.I,
)


@dataclass
class ShotIssue:
    severity: str  # critical | warning
    category: str
    message: str
    shot_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "severity": self.severity,
            "category": self.category,
            "message": self.message,
            "shot_id": self.shot_id,
        }


@dataclass
class ShotValidationReport:
    shot_count: int
    node_count: int
    edge_count: int
    object_count: int
    animation_count: int
    distinct_layouts: list[str]
    critical_count: int
    warning_count: int
    passed: bool
    issues: list[ShotIssue] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "shot_count": self.shot_count,
            "node_count": self.node_count,
            "edge_count": self.edge_count,
            "object_count": self.object_count,
            "animation_count": self.animation_count,
            "distinct_layouts": self.distinct_layouts,
            "critical_count": self.critical_count,
            "warning_count": self.warning_count,
            "passed": self.passed,
            "issues": [i.to_dict() for i in self.issues],
        }


def looks_like_director_instruction(text: str | None) -> bool:
    if not text:
        return False
    normalized = re.sub(r"[\u2010-\u2015\u2212]", "-", text)
    return bool(_DIRECTOR_PROSE_RE.search(normalized))


def validate_shot(shot: VisualShot) -> list[ShotIssue]:
    issues: list[ShotIssue] = []
    sid = shot.shot_id

    # 1. Never allow director prose in viewer-facing text
    if looks_like_director_instruction(shot.title):
        issues.append(ShotIssue(
            severity="critical",
            category="director_instruction_leak",
            message=f"Shot '{sid}' title looks like an internal director instruction: '{shot.title}'.",
            shot_id=sid,
        ))

    for obj in shot.objects:
        if obj.text and looks_like_director_instruction(obj.text):
            issues.append(ShotIssue(
                severity="critical",
                category="director_instruction_leak",
                message=f"Object '{obj.id}' text looks like a director instruction: '{obj.text}'.",
                shot_id=sid,
            ))

    for term in shot.equation_terms:
        if looks_like_director_instruction(term):
            issues.append(ShotIssue(
                severity="critical",
                category="director_instruction_leak",
                message=f"Equation term looks like a director instruction: '{term}'.",
                shot_id=sid,
            ))

    for text in [shot.subtitle, *[n.label for n in shot.nodes], *[n.value_text for n in shot.nodes],
                 *[n.secondary_text for n in shot.nodes], *[e.label for e in shot.edges],
                 *[e.pulse_label for e in shot.animations], *[e.new_value for e in shot.animations],
                 *[e.new_secondary_value for e in shot.animations]]:
        if looks_like_director_instruction(text):
            issues.append(ShotIssue("critical","director_instruction_leak","Director instruction in visual graph",sid))
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,79}", sid):
        issues.append(ShotIssue("critical","unsafe_id","Unsafe shot identifier",sid))

    # 2. Directed graph topology preservation
    node_ids = {n.id for n in shot.nodes}
    if len(node_ids) != len(shot.nodes):
        issues.append(ShotIssue(
            severity="critical",
            category="duplicate_node_id",
            message=f"Shot '{sid}' contains duplicate node IDs.",
            shot_id=sid,
        ))

    edge_ids = {e.id for e in shot.edges}
    if len(edge_ids) != len(shot.edges):
        issues.append(ShotIssue(
            severity="critical",
            category="duplicate_edge_id",
            message=f"Shot '{sid}' contains duplicate edge IDs.",
            shot_id=sid,
        ))

    for e in shot.edges:
        if e.from_id not in node_ids or e.to_id not in node_ids:
            issues.append(ShotIssue(
                severity="critical",
                category="invalid_edge_reference",
                message=f"Edge '{e.id}' references missing node(s): {e.from_id} -> {e.to_id}.",
                shot_id=sid,
            ))

    # 3. Validate layout-required content
    if shot.layout in {ShotLayout.FULL_GRAPH, ShotLayout.CODE_WITH_GRAPH}:
        if len(shot.nodes) < 2:
            issues.append(ShotIssue(
                severity="critical",
                category="missing_graph",
                message=f"Shot '{sid}' uses layout '{shot.layout.value}' with fewer than 2 graph nodes.",
                shot_id=sid,
            ))
    if shot.layout in {ShotLayout.FULL_CODE, ShotLayout.CODE_WITH_GRAPH}:
        if not shot.code_snippet or not str(shot.code_snippet.get("code") or "").strip():
            issues.append(ShotIssue(
                severity="critical",
                category="missing_code",
                message=f"Shot '{sid}' uses layout '{shot.layout.value}' without a pinned code_snippet.",
                shot_id=sid,
            ))

    # 4. Validate animation event targets
    obj_ids = {o.id for o in shot.objects}
    valid_targets = node_ids | edge_ids | obj_ids | {"character", "camera", "code", "equation", "graph"}
    for ev in shot.animations:
        if ev.target_id not in valid_targets:
            issues.append(ShotIssue(
                severity="critical",
                category="invalid_animation_target",
                message=f"Animation '{ev.id}' ({ev.action.value}) targets unknown ID '{ev.target_id}'.",
                shot_id=sid,
            ))
        if ev.action.value in {"trace_edge", "reverse_trace"} and ev.target_id not in edge_ids:
            issues.append(ShotIssue(
                severity="critical",
                category="invalid_edge_animation",
                message=f"Animation '{ev.id}' ({ev.action.value}) must target an edge ID, got '{ev.target_id}'.",
                shot_id=sid,
            ))

    # 5. Time bounds sanity
    if shot.end_ratio <= shot.start_ratio and shot.duration_seconds is None:
        issues.append(ShotIssue(
            severity="critical",
            category="invalid_shot_bounds",
            message=f"Shot '{sid}' has invalid start_ratio={shot.start_ratio} >= end_ratio={shot.end_ratio}.",
            shot_id=sid,
        ))

    if len(shot.animations) == 0:
        issues.append(ShotIssue(
            severity="warning",
            category="static_shot",
            message=f"Shot '{sid}' has zero animation events.",
            shot_id=sid,
        ))

    return issues


def validate_shot_plan(plan: ChapterShotPlan) -> ShotValidationReport:
    all_issues: list[ShotIssue] = []
    node_count = edge_count = object_count = anim_count = 0
    layouts: list[str] = []

    for shot in plan.shots:
        node_count += len(shot.nodes)
        edge_count += len(shot.edges)
        object_count += len(shot.objects)
        anim_count += len(shot.animations)
        layouts.append(shot.layout.value)
        all_issues.extend(validate_shot(shot))

    crit = sum(1 for i in all_issues if i.severity == "critical")
    warn = sum(1 for i in all_issues if i.severity == "warning")
    return ShotValidationReport(
        shot_count=len(plan.shots),
        node_count=node_count,
        edge_count=edge_count,
        object_count=object_count,
        animation_count=anim_count,
        distinct_layouts=sorted(set(layouts)),
        critical_count=crit,
        warning_count=warn,
        passed=crit == 0,
        issues=all_issues,
    )
