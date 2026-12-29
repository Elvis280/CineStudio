"""Educational objectives, adaptive chapter selection, and grounded execution flows (Milestone 8)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class EducationalObjective:
    objective_id: str
    statement: str
    category: str  # purpose | usage | stack | architecture | execution_flow | source_code
    required_evidence_types: list[str] = field(default_factory=list)


@dataclass
class ExecutionFlowStep:
    step_order: int
    label: str
    component_id: str | None
    description: str
    grounding: str  # directly_verified | architecture_inferred | conceptual


@dataclass
class ExecutionFlowPlan:
    flow_id: str
    title: str
    initiating_event: str
    entry_point: str
    output_or_state_change: str
    is_conceptual: bool
    steps: list[ExecutionFlowStep] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "flow_id": self.flow_id,
            "title": self.title,
            "initiating_event": self.initiating_event,
            "entry_point": self.entry_point,
            "output_or_state_change": self.output_or_state_change,
            "is_conceptual": self.is_conceptual,
            "steps": [
                {
                    "step_order": s.step_order,
                    "label": s.label,
                    "component_id": s.component_id,
                    "description": s.description,
                    "grounding": s.grounding,
                }
                for s in self.steps
            ],
        }


def plan_educational_objectives(
    *,
    repo_name: str,
    category: str,
    has_architecture: bool,
    has_source_excerpts: bool,
    has_usable_screenshots: bool,
) -> list[EducationalObjective]:
    """Produce explicit, repository-type-adapted learning objectives before chapter planning."""
    objs = [
        EducationalObjective(
            objective_id="obj_purpose",
            statement=f"Explain why {repo_name} exists and what problem it solves for its intended users.",
            category="purpose",
            required_evidence_types=["documentation"],
        ),
        EducationalObjective(
            objective_id="obj_stack",
            statement=f"Identify the core runtime technologies powering {repo_name} and the role each plays.",
            category="stack",
            required_evidence_types=["declared"],
        ),
    ]
    if category == "web_application":
        objs.append(
            EducationalObjective(
                objective_id="obj_ux",
                statement=f"Walk through the primary user-facing capabilities and interface of {repo_name}.",
                category="usage",
                required_evidence_types=["screenshot" if has_usable_screenshots else "documentation"],
            )
        )
    else:
        objs.append(
            EducationalObjective(
                objective_id="obj_usage",
                statement=f"Show how developers or operators use {repo_name} in a typical workflow.",
                category="usage",
                required_evidence_types=["documentation"],
            )
        )

    if has_architecture:
        objs.append(
            EducationalObjective(
                objective_id="obj_arch",
                statement=f"Trace how the major architectural components of {repo_name} interact.",
                category="architecture",
                required_evidence_types=["provider_inferred"],
            )
        )

    objs.append(
        EducationalObjective(
            objective_id="obj_flow",
            statement=f"Follow one primary execution flow in {repo_name} from input event to final output.",
            category="execution_flow",
            required_evidence_types=["directly_observed" if has_source_excerpts else "provider_inferred"],
        )
    )

    if has_source_excerpts:
        objs.append(
            EducationalObjective(
                objective_id="obj_source",
                statement=f"Inspect a pinned source excerpt showing where {repo_name}'s core behavior lives.",
                category="source_code",
                required_evidence_types=["directly_observed"],
            )
        )
    return objs


def select_adaptive_chapters(
    *,
    category: str,
    has_architecture: bool,
    has_source_excerpts: bool,
    has_usable_screenshots: bool,
) -> list[dict[str, str]]:
    """Select an adaptive, non-cookie-cutter chapter sequence based on repo type & available evidence."""
    if category == "web_application":
        chapters = [
            {"id": "hook_purpose", "template": "mascot_intro", "reason": "Engage viewers with the user problem solved"},
            {"id": "problem_solution", "template": "problem_solution", "reason": "Contrast manual workflow vs app experience"},
        ]
        if has_usable_screenshots:
            chapters.append({"id": "app_demo", "template": "app_screenshot", "reason": "Usable live screenshot evidence available"})
        chapters.append({"id": "user_journey", "template": "user_flow", "reason": "Trace primary user journey"})
        chapters.append({"id": "tech_stack", "template": "tech_stack", "reason": "Explain core runtime technology roles"})
        if has_architecture:
            chapters.append({"id": "architecture", "template": "diagram_overview", "reason": "Map major system boundaries"})
        if has_source_excerpts:
            chapters.append({"id": "source_walkthrough", "template": "code_walkthrough", "reason": "Grounded pinned source available"})
        chapters.append({"id": "summary", "template": "mascot_outro", "reason": "Reinforce key takeaways"})
        return chapters

    # Library / framework / CLI / backend / developer tool (no forced screenshot chapter!)
    chapters = [
        {"id": "hook_purpose", "template": "mascot_intro", "reason": "Introduce project purpose & motivation"},
        {"id": "problem_solution", "template": "problem_solution", "reason": "Explain why developers choose this abstraction"},
        {"id": "tech_stack", "template": "tech_stack", "reason": "Explain core runtime dependency roles"},
    ]
    if has_architecture:
        chapters.append({"id": "architecture", "template": "diagram_overview", "reason": "High-level component map"})
        chapters.append({"id": "architecture_focus", "template": "diagram_focus", "reason": "Zoom into central runtime component"})
    chapters.append({"id": "execution_flow", "template": "user_flow", "reason": "Trace primary request/developer execution flow"})
    if has_source_excerpts:
        chapters.append({"id": "source_walkthrough", "template": "code_walkthrough", "reason": "Show verified pinned source excerpt"})
    chapters.append({"id": "summary", "template": "mascot_outro", "reason": "Recap architecture and next deep-dive options"})
    return chapters
