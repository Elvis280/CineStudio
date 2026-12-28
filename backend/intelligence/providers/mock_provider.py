"""Deterministic mock LLM provider for automated tests and local pipeline development."""

from __future__ import annotations

from typing import TypeVar

from pydantic import BaseModel

from backend.intelligence.provider import LLMProvider
from backend.models.evidence import EvidenceReference
from backend.models.generation import GenerationMode, RepositoryCategory
from backend.models.storyboard import (
    AnimationAction,
    AnimationCue,
    AssetReference,
    AssetStatus,
    ChapterPlan,
    CharacterInstruction,
    CharacterPosition,
    NarrationSegment,
    PlannedChapter,
    SceneTemplate,
    VideoScene,
    VisualElement,
)

T = TypeVar("T", bound=BaseModel)


class MockLLMProvider(LLMProvider):
    """Produces strictly grounded, deterministic chapter plans, scripts, and scenes.

    Clearly flagged with `is_mock = True` so mock outputs are never confused with real LLM calls.
    """

    def __init__(self, *, model_name: str = "deterministic-mock-v1") -> None:
        self._model_name = model_name

    @property
    def provider_name(self) -> str:
        return "mock"

    @property
    def model_name(self) -> str:
        return self._model_name

    @property
    def is_mock(self) -> bool:
        return True

    async def generate_structured(
        self,
        *,
        task_name: str,
        system_prompt: str,
        user_payload: dict,
        response_model: type[T],
        max_retries: int = 2,
    ) -> T:
        if task_name in {"plan_chapters", "chapter_planning"}:
            return response_model.model_validate(self._plan_chapters(user_payload))
        if task_name in {"generate_scene", "visual_direction"}:
            return response_model.model_validate(self._generate_scene(user_payload))
        if task_name == "scriptwriting":
            return response_model.model_validate(self._write_narration(user_payload))
        raise ValueError(f"MockLLMProvider does not support task_name='{task_name}'.")

    def _write_narration(self, payload: dict) -> dict:
        """Return grounded narration segments without coupling to visual direction."""
        scene_id = payload["scene_id"]
        repo_name = payload.get("repository", "repository")
        description = payload.get("description") or f"the {repo_name} repository"
        template = payload.get("template", SceneTemplate.PROBLEM_SOLUTION.value)
        ev_ids: list[str] = list(payload.get("evidence_ids") or [])[:3]
        techs: list[dict] = list(payload.get("core_technologies") or [])
        comp_list: list[dict] = list(payload.get("components") or [])
        source_files: list[dict] = list(payload.get("source_files") or [])
        uncertainty_note: str | None = None

        if template == SceneTemplate.MASCOT_INTRO.value:
            text = f"Welcome to {repo_name}. {description.rstrip('.')}."
        elif template == SceneTemplate.TECH_STACK.value:
            names = [t["name"] for t in techs[:5]] or ["its indexed source files"]
            text = f"Based on repository manifests, core technologies include {', '.join(names)}."
        elif template in {SceneTemplate.DIAGRAM_OVERVIEW.value, SceneTemplate.DIAGRAM_FOCUS.value}:
            names = [c["name"] for c in comp_list[:4]]
            if names:
                text = (
                    f"The architecture diagram highlights {', '.join(names)}. "
                    "Treat these relationships as a guide because the hosted diagram does not verify the commit."
                )
                uncertainty_note = "Hosted architecture artifact commit is unverified."
            else:
                text = f"No verified architecture diagram is available for {repo_name} yet."
                uncertainty_note = "Architecture diagram unavailable."
        elif template == SceneTemplate.CODE_WALKTHROUGH.value and source_files:
            path = source_files[0]["path"]
            text = f"To ground this component in code, we inspect {path} at the indexed commit."
        elif template == SceneTemplate.USER_FLOW.value:
            names = [c["name"] for c in comp_list[:3]]
            text = (
                f"Following the primary flow, execution moves across {' to '.join(names)}."
                if names
                else "Following the primary flow starts at the indexed repository entry points."
            )
        elif template == SceneTemplate.APP_SCREENSHOT.value:
            text = f"Here we reserve space for a captured view of {repo_name}. No screenshot has been captured yet."
            uncertainty_note = "Screenshot asset is unresolved."
        elif template == SceneTemplate.MASCOT_OUTRO.value:
            text = f"That wraps up our evidence-grounded overview of {repo_name}."
        else:
            text = f"In this walkthrough we focus on what {repo_name} provides according to indexed evidence."

        return {
            "segments": [
                {
                    "segment_id": f"{scene_id}_seg_0",
                    "text": text,
                    "evidence_ids": ev_ids,
                    "uncertainty_note": uncertainty_note,
                }
            ]
        }

    def _plan_chapters(self, payload: dict) -> dict:
        mode = payload.get("mode", GenerationMode.OVERVIEW.value)
        category = payload.get("repository_category", RepositoryCategory.OTHER_OR_UNKNOWN.value)
        repo_name = payload.get("repository", "repository")
        arch_available = bool(payload.get("architecture_available", False))
        has_deployed_app = bool(payload.get("has_deployed_app_evidence", False))
        ev_ids: list[str] = list(payload.get("evidence_ids") or [])
        components: list[dict] = list(payload.get("components") or [])
        selected_comp = payload.get("selected_component")

        def pick_ev(limit: int = 2) -> list[str]:
            return ev_ids[:limit]

        chapters: list[dict] = []

        if mode == GenerationMode.COMPONENT_DEEP_DIVE.value and isinstance(selected_comp, dict):
            comp_name = selected_comp.get("name", "Component")
            comp_id = selected_comp.get("id", "comp:unknown")
            chapters = [
                {
                    "chapter_id": "ch_1_component_purpose",
                    "order": 1,
                    "title": f"Introducing {comp_name}",
                    "learning_objective": f"Understand the role of {comp_name} inside {repo_name}.",
                    "explanation_scope": "Purpose, group placement, and repository boundaries.",
                    "component_ids": [comp_id],
                    "required_evidence_ids": pick_ev(3),
                    "suggested_templates": [SceneTemplate.DIAGRAM_FOCUS.value],
                },
                {
                    "chapter_id": "ch_2_source_walkthrough",
                    "order": 2,
                    "title": f"Inside {comp_name}",
                    "learning_objective": "Connect the architecture component to validated source files.",
                    "explanation_scope": "Primary files and grounded implementation observations.",
                    "component_ids": [comp_id],
                    "required_evidence_ids": pick_ev(4),
                    "suggested_templates": [SceneTemplate.CODE_WALKTHROUGH.value],
                },
                {
                    "chapter_id": "ch_3_interactions",
                    "order": 3,
                    "title": f"How {comp_name} Connects",
                    "learning_objective": "Trace neighboring components and open implementation questions.",
                    "explanation_scope": "Incoming and outgoing connections plus unresolved items.",
                    "component_ids": [comp_id] + [c["id"] for c in components[:2] if c.get("id") != comp_id],
                    "required_evidence_ids": pick_ev(3),
                    "suggested_templates": [SceneTemplate.USER_FLOW.value, SceneTemplate.MASCOT_OUTRO.value],
                },
            ]
            return ChapterPlan(
                mode=mode,
                repository_category=category,
                rationale=(
                    f"Component deep dive centered on '{comp_name}' using bounded subgraph context."
                ),
                chapters=[PlannedChapter.model_validate(c) for c in chapters],
            ).model_dump()

        # OVERVIEW mode adapted by repository category and available evidence
        top_comp_ids = [c["id"] for c in components[:4] if c.get("id")]
        order = 1

        chapters.append(
            {
                "chapter_id": "ch_1_intro",
                "order": order,
                "title": f"Meet {repo_name}",
                "learning_objective": "Introduce the project purpose and who it is built for.",
                "explanation_scope": "Repository description and high-level purpose.",
                "component_ids": [],
                "required_evidence_ids": pick_ev(2),
                "suggested_templates": [SceneTemplate.MASCOT_INTRO.value],
            }
        )
        order += 1

        chapters.append(
            {
                "chapter_id": "ch_2_purpose",
                "order": order,
                "title": "Core Purpose and Features",
                "learning_objective": "Explain the problem the project solves using repository evidence.",
                "explanation_scope": (
                    "Developer usage and core library capabilities."
                    if category == RepositoryCategory.LIBRARY_OR_FRAMEWORK.value
                    else "Key capabilities supported by indexed metadata and README."
                ),
                "component_ids": [],
                "required_evidence_ids": pick_ev(3),
                "suggested_templates": [SceneTemplate.PROBLEM_SOLUTION.value],
            }
        )
        order += 1

        # Include app_screenshot slot only when there is actual web/app evidence
        if has_deployed_app and category == RepositoryCategory.WEB_APPLICATION.value:
            chapters.append(
                {
                    "chapter_id": "ch_3_app_demo",
                    "order": order,
                    "title": "Application Preview",
                    "learning_objective": "Preview the user-facing application interface (screenshot placeholder).",
                    "explanation_scope": "Unresolved screenshot request for future Playwright capture.",
                    "component_ids": [],
                    "required_evidence_ids": pick_ev(2),
                    "suggested_templates": [SceneTemplate.APP_SCREENSHOT.value],
                }
            )
            order += 1

        chapters.append(
            {
                "chapter_id": "ch_tech_stack",
                "order": order,
                "title": "Technology Stack",
                "learning_objective": "Explain the core runtime technologies and separate them from examples/tests.",
                "explanation_scope": "Core runtime stack based on verified manifest evidence.",
                "component_ids": [],
                "required_evidence_ids": pick_ev(4),
                "suggested_templates": [SceneTemplate.TECH_STACK.value],
            }
        )
        order += 1

        if arch_available and top_comp_ids:
            chapters.append(
                {
                    "chapter_id": "ch_architecture",
                    "order": order,
                    "title": "Architecture Walkthrough",
                    "learning_objective": "Walk through the major components from the stored architecture diagram.",
                    "explanation_scope": "High-level components and connections, noting version uncertainty.",
                    "component_ids": top_comp_ids,
                    "required_evidence_ids": pick_ev(4),
                    "suggested_templates": [SceneTemplate.DIAGRAM_OVERVIEW.value],
                }
            )
            order += 1

        flow_title = (
            "Primary Execution Flow"
            if category in {
                RepositoryCategory.LIBRARY_OR_FRAMEWORK.value,
                RepositoryCategory.API_SERVICE.value,
                RepositoryCategory.CLI_TOOL.value,
                RepositoryCategory.MACHINE_LEARNING_PROJECT.value,
            }
            else "Primary User Journey"
        )
        chapters.append(
            {
                "chapter_id": "ch_primary_flow",
                "order": order,
                "title": flow_title,
                "learning_objective": "Trace how requests, data, or developer calls move through the repository.",
                "explanation_scope": "Entry points and connected architecture components.",
                "component_ids": top_comp_ids[:3],
                "required_evidence_ids": pick_ev(3),
                "suggested_templates": [SceneTemplate.USER_FLOW.value],
            }
        )
        order += 1

        chapters.append(
            {
                "chapter_id": "ch_summary",
                "order": order,
                "title": "Wrap-Up and Next Steps",
                "learning_objective": "Summarize takeaways and flag any unresolved limitations.",
                "explanation_scope": "Key points and transparency about analysis coverage.",
                "component_ids": [],
                "required_evidence_ids": pick_ev(2),
                "suggested_templates": [SceneTemplate.MASCOT_OUTRO.value],
            }
        )

        return ChapterPlan(
            mode=mode,
            repository_category=category,
            rationale=(
                f"Adapted overview plan for '{category}' repository; "
                f"architecture_available={arch_available}, has_deployed_app={has_deployed_app}."
            ),
            chapters=[PlannedChapter.model_validate(c) for c in chapters],
        ).model_dump()

    def _generate_scene(self, payload: dict) -> dict:
        scene_id = payload["scene_id"]
        chapter_id = payload["chapter_id"]
        template = SceneTemplate(payload["template"])
        title = payload.get("chapter_title", "Overview")
        repo_name = payload.get("repository", "repository")
        description = payload.get("description") or f"the {repo_name} repository"
        ev_ids: list[str] = list(payload.get("evidence_ids") or [])
        comp_list: list[dict] = list(payload.get("components") or [])
        techs: list[dict] = list(payload.get("core_technologies") or [])
        source_files: list[dict] = list(payload.get("source_files") or [])
        arch_version_status = payload.get("architecture_version_status", "unknown")
        has_app_screenshot = bool(payload.get("has_deployed_app_evidence", False))

        used_ev = ev_ids[:3]
        ev_refs = [EvidenceReference(evidence_id=eid) for eid in used_ev]
        comp_ids = [c["id"] for c in comp_list if c.get("id")][:4]

        visual_elements: list[VisualElement] = [
            VisualElement(
                element_id=f"{scene_id}_title",
                element_type="title",
                content=title,
            )
        ]
        asset_requests: list[AssetReference] = []
        character = CharacterInstruction(
            position=CharacterPosition.LEFT,
            action=AnimationAction.EXPLAIN,
            target_element_id=f"{scene_id}_title",
        )
        cues: list[AnimationCue] = []
        uncertainty_note: str | None = None

        if template == SceneTemplate.MASCOT_INTRO:
            text = f"Welcome to {repo_name}. {description.rstrip('.')}."
            character = CharacterInstruction(
                position=CharacterPosition.CENTER,
                action=AnimationAction.ENTER,
                target_element_id=f"{scene_id}_title",
            )
            cues.append(
                AnimationCue(
                    cue_id=f"{scene_id}_cue_1",
                    action=AnimationAction.REVEAL,
                    target_id=f"{scene_id}_title",
                    trigger_phrase="Welcome to",
                    occurrence_index=0,
                )
            )
        elif template == SceneTemplate.PROBLEM_SOLUTION:
            text = (
                f"In this walkthrough we focus on what {repo_name} actually provides "
                f"according to its indexed metadata and documentation."
            )
            cues.append(
                AnimationCue(
                    cue_id=f"{scene_id}_cue_1",
                    action=AnimationAction.HIGHLIGHT,
                    target_id=f"{scene_id}_title",
                    trigger_phrase="what",
                    occurrence_index=0,
                )
            )
        elif template == SceneTemplate.APP_SCREENSHOT:
            slot_id = f"{scene_id}_screenshot_slot"
            asset_id = f"asset:screenshot:{repo_name.lower().replace('/', '_')}"
            visual_elements.append(
                VisualElement(
                    element_id=slot_id,
                    element_type="screenshot_slot",
                    content="Application screenshot pending capture",
                    target_ref=asset_id,
                )
            )
            asset_requests.append(
                AssetReference(
                    asset_id=asset_id,
                    asset_type="screenshot",
                    status=AssetStatus.UNRESOLVED,
                    description=(
                        "Unresolved application screenshot placeholder. "
                        "Must be captured later via Playwright."
                    ),
                )
            )
            text = (
                f"Here we reserve space for a captured view of {repo_name}. "
                f"No screenshot has been captured yet."
            )
            uncertainty_note = "Screenshot asset is unresolved and must not be claimed as captured."
            cues.append(
                AnimationCue(
                    cue_id=f"{scene_id}_cue_1",
                    action=AnimationAction.REVEAL,
                    target_id=slot_id,
                    scene_event="scene_start",
                )
            )
        elif template == SceneTemplate.TECH_STACK:
            tech_names = [t["name"] for t in techs[:5]] or ["its indexed source files"]
            for idx, t_name in enumerate(tech_names):
                visual_elements.append(
                    VisualElement(
                        element_id=f"{scene_id}_tech_{idx}",
                        element_type="tech_badge",
                        content=t_name,
                    )
                )
            text = (
                f"Based on the repository manifests and language statistics, core technologies "
                f"include {', '.join(tech_names)}."
            )
            cues.append(
                AnimationCue(
                    cue_id=f"{scene_id}_cue_1",
                    action=AnimationAction.REVEAL,
                    target_id=f"{scene_id}_tech_0",
                    trigger_phrase="core technologies",
                    occurrence_index=0,
                )
            )
        elif template in {SceneTemplate.DIAGRAM_OVERVIEW, SceneTemplate.DIAGRAM_FOCUS}:
            comp_names = [c["name"] for c in comp_list[:4]]
            for idx, comp in enumerate(comp_list[:4]):
                visual_elements.append(
                    VisualElement(
                        element_id=f"{scene_id}_comp_{idx}",
                        element_type="component_node",
                        content=comp["name"],
                        target_ref=comp["id"],
                    )
                )
            if arch_version_status == "unknown":
                uncertainty_note = (
                    "Hosted GitDiagram artifact does not report a commit SHA; "
                    "exact alignment with the indexed commit is unverified."
                )
            if comp_names:
                text = (
                    f"The architecture diagram highlights {', '.join(comp_names)}. "
                    f"Because the hosted diagram does not verify the exact commit, "
                    f"treat these relationships as an architectural guide rather than static proof."
                )
                cues.append(
                    AnimationCue(
                        cue_id=f"{scene_id}_cue_1",
                        action=AnimationAction.ZOOM if template == SceneTemplate.DIAGRAM_FOCUS else AnimationAction.DRAW,
                        target_id=f"{scene_id}_comp_0",
                        trigger_phrase="architecture diagram",
                        occurrence_index=0,
                    )
                )
            else:
                text = (
                    f"No verified architecture diagram is available for {repo_name} yet, "
                    f"so we rely strictly on indexed repository structure and manifests."
                )
                uncertainty_note = "Architecture diagram unavailable."
        elif template == SceneTemplate.CODE_WALKTHROUGH:
            paths = [s["path"] for s in source_files[:2]]
            if paths:
                visual_elements.append(
                    VisualElement(
                        element_id=f"{scene_id}_code_0",
                        element_type="code_block",
                        content=f"Source reference: {paths[0]}",
                        target_ref=paths[0],
                    )
                )
                text = (
                    f"To ground this component in code, we inspect {paths[0]} at the indexed commit "
                    f"rather than guessing behavior from names alone."
                )
                cues.append(
                    AnimationCue(
                        cue_id=f"{scene_id}_cue_1",
                        action=AnimationAction.HIGHLIGHT,
                        target_id=f"{scene_id}_code_0",
                        trigger_phrase=paths[0],
                        occurrence_index=0,
                    )
                )
            else:
                text = (
                    f"Direct source excerpts were not retrieved within budget for this scene, "
                    f"so implementation details remain open for inspection."
                )
                uncertainty_note = "Source excerpts unavailable within generation budget."
        elif template == SceneTemplate.USER_FLOW:
            names = [c["name"] for c in comp_list[:3]]
            if names:
                flow_summary = " to ".join(names)
                text = f"Following the primary flow, execution moves across {flow_summary}."
            else:
                text = f"Following the primary flow starts at the repository entry points identified during indexing."
            cues.append(
                AnimationCue(
                    cue_id=f"{scene_id}_cue_1",
                    action=AnimationAction.POINT,
                    target_id=f"{scene_id}_title",
                    trigger_phrase="primary flow",
                    occurrence_index=0,
                )
            )
        else:  # MASCOT_OUTRO
            text = (
                f"That wraps up our evidence-grounded overview of {repo_name}. "
                f"Any unverified claims and missing assets remain flagged for follow-up."
            )
            character = CharacterInstruction(
                position=CharacterPosition.RIGHT,
                action=AnimationAction.EXIT,
                target_element_id=f"{scene_id}_title",
            )
            cues.append(
                AnimationCue(
                    cue_id=f"{scene_id}_cue_1",
                    action=AnimationAction.TRANSITION,
                    target_id=f"{scene_id}_title",
                    scene_event="scene_end",
                )
            )

        scene = VideoScene(
            scene_id=scene_id,
            chapter_id=chapter_id,
            template=template,
            title=title,
            narration=[
                NarrationSegment(
                    segment_id=f"{scene_id}_seg_0",
                    text=text,
                    evidence_ids=used_ev,
                    uncertainty_note=uncertainty_note,
                )
            ],
            evidence_references=ev_refs,
            visual_elements=visual_elements,
            character=character,
            animation_cues=cues,
            component_ids=comp_ids,
            asset_requests=asset_requests,
            duration_seconds=None,
        )
        return scene.model_dump()
