"""Educational objectives, adaptive chapter selection, and grounded execution flows (Milestone 8)."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class EducationalObjective:
    objective_id: str
    statement: str
    category: str  # purpose | usage | stack | architecture | execution_flow | source_code
    required_evidence_types: list[str] = field(default_factory=list)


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
    web = category == "web_application"
    chapters = [
        {"id": "hook_purpose", "template": "mascot_intro", "reason": "Introduce project purpose and motivation"},
        {"id": "problem_solution", "template": "problem_solution", "reason": "Explain the problem this project solves"},
    ]
    if web and has_usable_screenshots:
        chapters.append({"id": "app_demo", "template": "app_screenshot", "reason": "Usable live screenshot evidence available"})
    if has_architecture:
        chapters.append({"id": "architecture", "template": "diagram_overview", "reason": "Map major system boundaries"})
        if not web:
            chapters.append({"id": "architecture_focus", "template": "diagram_focus", "reason": "Explain the central runtime component"})
    chapters.append({"id": "execution_flow", "template": "user_flow", "reason": "Trace primary user or developer execution flow"})
    chapters.append({"id": "tech_stack", "template": "tech_stack", "reason": "Explain core runtime technology roles"})
    if has_source_excerpts:
        chapters.append({"id": "source_walkthrough", "template": "code_walkthrough", "reason": "Grounded pinned source available"})
    chapters.append({"id": "summary", "template": "mascot_outro", "reason": "Reinforce key takeaways"})
    return chapters
