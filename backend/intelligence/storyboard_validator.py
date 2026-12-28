"""Structural and evidence-grounded validation for VideoStoryboard artifacts."""

from __future__ import annotations

import re

from backend.models.evidence import EvidenceRegistry
from backend.models.generation import ValidationIssue, ValidationReport
from backend.models.knowledge_graph import KnowledgeGraph, NodeType
from backend.models.storyboard import (
    AnimationAction,
    AssetStatus,
    CharacterPosition,
    SceneTemplate,
    VideoStoryboard,
)

_FORBIDDEN_CODE_RE = re.compile(
    r"(<\s*script\b|javascript:|on(?:click|load|error)\s*=|<\s*style\b|\beval\s*\()",
    re.IGNORECASE,
)


def validate_storyboard(
    storyboard: VideoStoryboard,
    evidence_registry: EvidenceRegistry,
    knowledge_graph: KnowledgeGraph,
) -> ValidationReport:
    """Validate IDs, templates, evidence refs, animation triggers, and safety rules."""
    issues: list[ValidationIssue] = []
    valid_evidence_ids = evidence_registry.all_ids()
    valid_component_ids = {
        n.id for n in knowledge_graph.nodes if n.node_type == NodeType.COMPONENT
    }
    valid_templates = {t.value for t in SceneTemplate}
    valid_actions = {a.value for a in AnimationAction}
    valid_positions = {p.value for p in CharacterPosition}
    valid_scene_events = {"scene_start", "scene_end", "after_previous"}

    seen_chapter_ids: set[str] = set()
    seen_scene_ids: set[str] = set()

    for chapter in storyboard.chapters:
        if chapter.chapter_id in seen_chapter_ids:
            issues.append(
                ValidationIssue(
                    severity="error",
                    code="DUPLICATE_CHAPTER_ID",
                    message=f"Duplicate chapter ID: '{chapter.chapter_id}'.",
                    chapter_id=chapter.chapter_id,
                )
            )
        seen_chapter_ids.add(chapter.chapter_id)

        for scene in chapter.scenes:
            if scene.scene_id in seen_scene_ids:
                issues.append(
                    ValidationIssue(
                        severity="error",
                        code="DUPLICATE_SCENE_ID",
                        message=f"Duplicate scene ID: '{scene.scene_id}'.",
                        scene_id=scene.scene_id,
                        chapter_id=chapter.chapter_id,
                    )
                )
            seen_scene_ids.add(scene.scene_id)

            if scene.template.value not in valid_templates:
                issues.append(
                    ValidationIssue(
                        severity="error",
                        code="INVALID_TEMPLATE",
                        message=f"Unsupported scene template: '{scene.template}'.",
                        scene_id=scene.scene_id,
                        chapter_id=chapter.chapter_id,
                    )
                )

            if scene.duration_seconds is not None:
                issues.append(
                    ValidationIssue(
                        severity="warning",
                        code="DURATION_SET_EARLY",
                        message="Scene duration_seconds should remain unset until audio synthesis.",
                        scene_id=scene.scene_id,
                        chapter_id=chapter.chapter_id,
                    )
                )

            # Check evidence IDs on scene and narration segments
            for ev_ref in scene.evidence_references:
                if ev_ref.evidence_id not in valid_evidence_ids:
                    issues.append(
                        ValidationIssue(
                            severity="error",
                            code="INVALID_EVIDENCE_ID",
                            message=f"Scene references unknown evidence ID: '{ev_ref.evidence_id}'.",
                            scene_id=scene.scene_id,
                            chapter_id=chapter.chapter_id,
                        )
                    )

            full_narration = scene.full_narration_text
            full_narration_lower = full_narration.lower()

            for seg in scene.narration:
                if _FORBIDDEN_CODE_RE.search(seg.text):
                    issues.append(
                        ValidationIssue(
                            severity="error",
                            code="EXECUTABLE_CONTENT_DETECTED",
                            message="Narration contains disallowed executable markup or script pattern.",
                            scene_id=scene.scene_id,
                            chapter_id=chapter.chapter_id,
                        )
                    )
                for eid in seg.evidence_ids:
                    if eid not in valid_evidence_ids:
                        issues.append(
                            ValidationIssue(
                                severity="error",
                                code="INVALID_NARRATION_EVIDENCE_ID",
                                message=f"Narration segment '{seg.segment_id}' references unknown evidence ID: '{eid}'.",
                                scene_id=scene.scene_id,
                                chapter_id=chapter.chapter_id,
                            )
                        )

            # Check component IDs
            for cid in scene.component_ids:
                if cid not in valid_component_ids:
                    issues.append(
                        ValidationIssue(
                            severity="error",
                            code="INVALID_COMPONENT_ID",
                            message=f"Scene references unknown architecture component ID: '{cid}'.",
                            scene_id=scene.scene_id,
                            chapter_id=chapter.chapter_id,
                        )
                    )

            # Check visual elements for forbidden executable content
            element_ids: set[str] = set()
            for elem in scene.visual_elements:
                element_ids.add(elem.element_id)
                if _FORBIDDEN_CODE_RE.search(elem.content):
                    issues.append(
                        ValidationIssue(
                            severity="error",
                            code="EXECUTABLE_VISUAL_ELEMENT",
                            message=f"Visual element '{elem.element_id}' contains forbidden executable content.",
                            scene_id=scene.scene_id,
                            chapter_id=chapter.chapter_id,
                        )
                    )

            unresolved_asset_ids = {
                a.asset_id for a in scene.asset_requests if a.status == AssetStatus.UNRESOLVED
            }
            valid_targets = element_ids | unresolved_asset_ids | valid_component_ids

            # Check character instructions
            if scene.character.position.value not in valid_positions:
                issues.append(
                    ValidationIssue(
                        severity="error",
                        code="INVALID_CHARACTER_POSITION",
                        message=f"Unsupported character position: '{scene.character.position}'.",
                        scene_id=scene.scene_id,
                        chapter_id=chapter.chapter_id,
                    )
                )
            if scene.character.action.value not in valid_actions:
                issues.append(
                    ValidationIssue(
                        severity="error",
                        code="INVALID_CHARACTER_ACTION",
                        message=f"Unsupported character action: '{scene.character.action}'.",
                        scene_id=scene.scene_id,
                        chapter_id=chapter.chapter_id,
                    )
                )

            # Check animation cues and trigger phrase occurrences
            for cue in scene.animation_cues:
                if cue.action.value not in valid_actions:
                    issues.append(
                        ValidationIssue(
                            severity="error",
                            code="INVALID_ANIMATION_ACTION",
                            message=f"Unsupported animation action: '{cue.action}'.",
                            scene_id=scene.scene_id,
                            chapter_id=chapter.chapter_id,
                        )
                    )
                if cue.target_id not in valid_targets:
                    issues.append(
                        ValidationIssue(
                            severity="error",
                            code="INVALID_ANIMATION_TARGET",
                            message=f"Animation cue '{cue.cue_id}' targets missing element/asset: '{cue.target_id}'.",
                            scene_id=scene.scene_id,
                            chapter_id=chapter.chapter_id,
                        )
                    )
                if cue.trigger_phrase:
                    occurrences = _find_phrase_occurrences(
                        full_narration_lower, cue.trigger_phrase.lower()
                    )
                    if not occurrences:
                        issues.append(
                            ValidationIssue(
                                severity="error",
                                code="TRIGGER_PHRASE_NOT_FOUND",
                                message=(
                                    f"Animation cue '{cue.cue_id}' trigger phrase "
                                    f"'{cue.trigger_phrase}' not found in scene narration."
                                ),
                                scene_id=scene.scene_id,
                                chapter_id=chapter.chapter_id,
                            )
                        )
                    elif cue.occurrence_index >= len(occurrences):
                        issues.append(
                            ValidationIssue(
                                severity="error",
                                code="INVALID_OCCURRENCE_INDEX",
                                message=(
                                    f"Animation cue '{cue.cue_id}' requested occurrence_index="
                                    f"{cue.occurrence_index}, but phrase '{cue.trigger_phrase}' "
                                    f"only occurs {len(occurrences)} time(s)."
                                ),
                                scene_id=scene.scene_id,
                                chapter_id=chapter.chapter_id,
                            )
                        )
                elif cue.scene_event not in valid_scene_events:
                    issues.append(
                        ValidationIssue(
                            severity="error",
                            code="MISSING_ANIMATION_TRIGGER",
                            message=(
                                f"Animation cue '{cue.cue_id}' requires either trigger_phrase "
                                f"or valid scene_event ({sorted(valid_scene_events)})."
                            ),
                            scene_id=scene.scene_id,
                            chapter_id=chapter.chapter_id,
                        )
                    )

            # Flag screenshot placeholders explicitly
            if scene.template == SceneTemplate.APP_SCREENSHOT and not scene.asset_requests:
                issues.append(
                    ValidationIssue(
                        severity="error",
                        code="MISSING_SCREENSHOT_ASSET_REQUEST",
                        message="app_screenshot scene must explicitly declare an unresolved AssetReference.",
                        scene_id=scene.scene_id,
                        chapter_id=chapter.chapter_id,
                    )
                )

    has_errors = any(i.severity == "error" for i in issues)
    return ValidationReport(
        is_valid=not has_errors,
        issues=issues,
        unresolved_factual_questions=list(storyboard.unresolved_questions),
    )


def _find_phrase_occurrences(haystack: str, needle: str) -> list[int]:
    if not needle:
        return []
    positions: list[int] = []
    start = 0
    while True:
        idx = haystack.find(needle, start)
        if idx == -1:
            break
        positions.append(idx)
        start = idx + 1
    return positions
