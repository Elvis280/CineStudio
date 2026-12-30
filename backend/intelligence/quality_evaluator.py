"""Bounded educational quality & grounding evaluator (Milestone 8 & 8.1).

Explicitly distinguishes STRUCTURAL validity (schema + existing evidence IDs)
from EDUCATIONAL quality (depth, why/how reasoning, specificity, flow coverage).
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from backend.models.storyboard import VideoStoryboard


@dataclass
class QualityIssue:
    severity: str  # critical | warning | info
    category: str
    message: str
    chapter_id: str | None = None
    scene_id: str | None = None
    suggested_action: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "severity": self.severity,
            "category": self.category,
            "message": self.message,
            "chapter_id": self.chapter_id,
            "scene_id": self.scene_id,
            "suggested_action": self.suggested_action,
        }


@dataclass
class QualityReport:
    storyboard_id: str
    chapter_count: int
    scene_count: int
    narration_word_count: int
    avg_words_per_chapter: float
    evidence_covered_segments: int
    total_narration_segments: int
    evidence_coverage_ratio: float
    visual_event_count: int
    reasoning_marker_count: int
    has_execution_flow_scene: bool
    structurally_valid: bool
    educationally_strong: bool
    critical_count: int
    warning_count: int
    info_count: int
    passed: bool
    issues: list[QualityIssue] = field(default_factory=list)
    chapters_needing_revision: list[str] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "storyboard_id": self.storyboard_id,
            "chapter_count": self.chapter_count,
            "scene_count": self.scene_count,
            "narration_word_count": self.narration_word_count,
            "avg_words_per_chapter": self.avg_words_per_chapter,
            "evidence_covered_segments": self.evidence_covered_segments,
            "total_narration_segments": self.total_narration_segments,
            "evidence_coverage_ratio": self.evidence_coverage_ratio,
            "visual_event_count": self.visual_event_count,
            "reasoning_marker_count": self.reasoning_marker_count,
            "has_execution_flow_scene": self.has_execution_flow_scene,
            "structurally_valid": self.structurally_valid,
            "educationally_strong": self.educationally_strong,
            "critical_count": self.critical_count,
            "warning_count": self.warning_count,
            "info_count": self.info_count,
            "passed": self.passed,
            "issues": [i.to_dict() for i in self.issues],
            "chapters_needing_revision": self.chapters_needing_revision,
            "limitations": self.limitations,
        }


_PROMO_WORDS = re.compile(r"\b(revolutionary|game-changing|world-class|best ever|magical|cutting-edge|seamlessly)\b", re.I)
_VERIFIED_ARCH_CLAIM = re.compile(r"\bverified\s+(?:architecture\s+|gitdiagram\s+)?connections?\b", re.I)
_HINGLISH_REASONING = re.compile(r"\u0915\u094d\u092f\u094b\u0902\u0915\u093f|\u0907\u0938\u0932\u093f\u090f|\u0924\u093e\u0915\u093f|\u0915\u0948\u0938\u0947|\u0907\u0938\u0938\u0947")
_REPORT_SPEAK = re.compile(r"\b(it is worth noting|according to our component analysis|as seen in its)\b", re.I)
_REASONING_MARKERS = re.compile(
    r"\b(because|instead|therefore|so that|allows|delegates|returns|dispatches|handles|triggers|forwards|passes|converts|ensures|prevents|separates|why|how)\b",
    re.I,
)


def evaluate_storyboard_quality(
    storyboard: VideoStoryboard,
    *,
    known_evidence_ids: set[str] | None = None,
    has_source_excerpts: bool = False,
    min_words_per_chapter_warning: int = 35,
    require_execution_flow: bool = False,
) -> QualityReport:
    """Evaluate BOTH structural grounding AND educational depth."""
    issues: list[QualityIssue] = []
    revision_set: set[str] = set()

    total_words = 0
    total_segs = 0
    covered_segs = 0
    visual_events = 0
    reasoning_count = 0
    openings: list[str] = []
    has_flow = False

    for ch in storyboard.chapters:
        ch_words = 0
        ch_reasoning = 0
        if not ch.learning_objective or len(ch.learning_objective.strip()) < 10:
            issues.append(QualityIssue(
                severity="warning",
                category="learning_objective",
                message=f"Chapter '{ch.chapter_id}' lacks a clear educational objective.",
                chapter_id=ch.chapter_id,
                suggested_action="Add a specific viewer learning objective before scripting.",
            ))
            revision_set.add(ch.chapter_id)

        for sc in ch.scenes:
            visual_events += len(sc.animation_cues)
            if sc.template.value in {"user_flow", "diagram_focus"}:
                has_flow = True
            if len(sc.animation_cues) > 8:
                issues.append(QualityIssue(
                    severity="warning",
                    category="visual_density",
                    message=f"Scene '{sc.scene_id}' has {len(sc.animation_cues)} animation cues (>8 may distract viewers).",
                    chapter_id=ch.chapter_id,
                    scene_id=sc.scene_id,
                    suggested_action="Consolidate secondary reveals into fewer purposeful events.",
                ))
            if sc.template.value == "code_walkthrough" and not has_source_excerpts:
                issues.append(QualityIssue(
                    severity="critical",
                    category="source_evidence",
                    message=f"Scene '{sc.scene_id}' uses code_walkthrough without verified pinned source excerpts.",
                    chapter_id=ch.chapter_id,
                    scene_id=sc.scene_id,
                    suggested_action="Retrieve pinned source excerpt or replace with diagram_focus/user_flow.",
                ))
                revision_set.add(ch.chapter_id)

            for idx, seg in enumerate(sc.narration):
                total_segs += 1
                words = seg.text.split()
                total_words += len(words)
                ch_words += len(words)
                rm = len(_REASONING_MARKERS.findall(seg.text)) + len(_HINGLISH_REASONING.findall(seg.text))
                reasoning_count += rm
                ch_reasoning += rm

                if idx == 0 and words:
                    openings.append(" ".join(words[:3]).lower())

                if seg.evidence_ids:
                    covered_segs += 1
                    if known_evidence_ids is not None:
                        bad = [eid for eid in seg.evidence_ids if eid not in known_evidence_ids]
                        if bad:
                            issues.append(QualityIssue(
                                severity="critical",
                                category="factual_grounding",
                                message=f"Segment '{seg.segment_id}' references unknown evidence ID(s): {bad}.",
                                chapter_id=ch.chapter_id,
                                scene_id=sc.scene_id,
                                suggested_action="Replace with verified evidence IDs or remove unsupported claim.",
                            ))
                            revision_set.add(ch.chapter_id)
                elif len(words) >= 12:
                    issues.append(QualityIssue(
                        severity="warning",
                        category="unsupported_claim",
                        message=f"Substantive narration segment '{seg.segment_id}' has no evidence IDs.",
                        chapter_id=ch.chapter_id,
                        scene_id=sc.scene_id,
                        suggested_action="Attach supporting evidence or mark as general explanatory context.",
                    ))
                    revision_set.add(ch.chapter_id)

                if _PROMO_WORDS.search(seg.text):
                    issues.append(QualityIssue(
                        severity="info",
                        category="tone",
                        message=f"Promotional phrasing detected in '{seg.segment_id}'.",
                        chapter_id=ch.chapter_id,
                        scene_id=sc.scene_id,
                        suggested_action="Prefer concrete technical explanations over marketing adjectives.",
                    ))

                if storyboard.architecture_version_status == "unknown" and _VERIFIED_ARCH_CLAIM.search(seg.text):
                    issues.append(QualityIssue(
                        severity="critical",
                        category="factual_accuracy",
                        message=f"Segment '{seg.segment_id}' calls GitDiagram connections 'verified' while architecture_version_status is 'unknown'.",
                        chapter_id=ch.chapter_id,
                        scene_id=sc.scene_id,
                        suggested_action="Describe GitDiagram relationships as inferred or mapped from an unverified commit version.",
                    ))
                    revision_set.add(ch.chapter_id)

                if _REPORT_SPEAK.search(seg.text):
                    issues.append(QualityIssue(
                        severity="info",
                        category="spoken_style",
                        message=f"Formal report phrasing detected in '{seg.segment_id}'.",
                        chapter_id=ch.chapter_id,
                        scene_id=sc.scene_id,
                        suggested_action="Rewrite in conversational spoken video style.",
                    ))

        # Educational depth check per chapter (prevents rubber-stamping shallow 20-word chapters!)
        if ch_words < min_words_per_chapter_warning:
            issues.append(QualityIssue(
                severity="warning",
                category="educational_depth",
                message=(
                    f"Chapter '{ch.chapter_id}' ('{ch.title}') is very shallow "
                    f"({ch_words} words; advisory threshold is ~{min_words_per_chapter_warning})."
                ),
                chapter_id=ch.chapter_id,
                suggested_action="Expand why/how explanation, concrete usage, or component interactions grounded in evidence.",
            ))
            revision_set.add(ch.chapter_id)

        if ch_words >= 15 and ch_reasoning == 0:
            issues.append(QualityIssue(
                severity="warning",
                category="explanation_reasoning",
                message=f"Chapter '{ch.chapter_id}' describes facts without explaining why or how behavior occurs.",
                chapter_id=ch.chapter_id,
                suggested_action="Add causal/mechanistic explanations (e.g., how inputs flow or why a design choice was made).",
            ))
            revision_set.add(ch.chapter_id)

    if require_execution_flow and not has_flow:
        issues.append(QualityIssue(
            severity="warning",
            category="execution_flow",
            message="Overview lacks a dedicated user_flow or diagram_focus execution-flow scene.",
            suggested_action="Add a chapter tracing one primary request or developer execution flow.",
        ))

    opening_counts = Counter(openings)
    for phrase, cnt in opening_counts.items():
        if cnt >= 2:
            issues.append(QualityIssue(
                severity="warning",
                category="repetition",
                message=f"Repeated scene opening '{phrase}...' used {cnt} times.",
                suggested_action="Vary chapter transitions to keep narration engaging.",
            ))

    n_chapters = max(1, len(storyboard.chapters))
    avg_w = round(total_words / n_chapters, 1)
    ratio = round(covered_segs / max(1, total_segs), 3)
    critical = sum(1 for i in issues if i.severity == "critical")
    warnings = sum(1 for i in issues if i.severity == "warning")
    info = sum(1 for i in issues if i.severity == "info")

    structurally_valid = critical == 0
    depth_warnings = sum(1 for i in issues if i.category in {"educational_depth", "explanation_reasoning", "execution_flow"})
    educationally_strong = structurally_valid and depth_warnings == 0

    return QualityReport(
        storyboard_id=storyboard.storyboard_id,
        chapter_count=len(storyboard.chapters),
        scene_count=sum(len(c.scenes) for c in storyboard.chapters),
        narration_word_count=total_words,
        avg_words_per_chapter=avg_w,
        evidence_covered_segments=covered_segs,
        total_narration_segments=total_segs,
        evidence_coverage_ratio=ratio,
        visual_event_count=visual_events,
        reasoning_marker_count=reasoning_count,
        has_execution_flow_scene=has_flow,
        structurally_valid=structurally_valid,
        educationally_strong=educationally_strong,
        critical_count=critical,
        warning_count=warnings,
        info_count=info,
        passed=structurally_valid and educationally_strong,
        issues=issues,
        chapters_needing_revision=sorted(revision_set),
        limitations=[
            "Automated evidence-ID checks verify existence, not semantic entailment between claim and source.",
            "Educational depth heuristics flag shallow or descriptive-only chapters; human or LLM review remains valuable.",
        ],
    )
