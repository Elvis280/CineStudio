"""Pre-render visual direction quality validator (Visual Quality Correction).

Distinguishes CRITICAL visual defects (which block final MP4 rendering, such as
literal placeholder labels or missing project-specific workflow data) from
stylistic WARNINGS (such as gesture repetition or low visual-beat density).
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any
from backend.models.shots import ChapterShotPlan
from backend.intelligence.shot_validator import validate_shot_plan, looks_like_director_instruction, is_placeholder_label


@dataclass
class VisualIssue:
    severity: str  # critical | warning | info
    category: str
    message: str
    scene_id: str | None = None
    suggested_action: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "severity": self.severity,
            "category": self.category,
            "message": self.message,
            "scene_id": self.scene_id,
            "suggested_action": self.suggested_action,
        }


@dataclass
class VisualValidationReport:
    scene_count: int
    total_visual_beats: int
    distinct_gestures: list[str]
    critical_count: int
    warning_count: int
    passed: bool
    issues: list[VisualIssue] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "scene_count": self.scene_count,
            "total_visual_beats": self.total_visual_beats,
            "distinct_gestures": self.distinct_gestures,
            "critical_count": self.critical_count,
            "warning_count": self.warning_count,
            "passed": self.passed,
            "issues": [i.to_dict() for i in self.issues],
        }


def _is_placeholder(text: str | None) -> bool:
    if text is None:
        return True
    cleaned = text.strip()
    if len(cleaned) < 4:
        return True
    return is_placeholder_label(cleaned)


def strip_legacy_director_text(scene: dict[str, Any]) -> int:
    """Remove old directive-only beats, never turn them into viewer copy.

    The validator still fails direct unsanitized payloads. This only repairs
    saved legacy scene beats before the production timeline is persisted.
    """
    beats=scene.get("visual_beats",[])
    safe=[b for b in beats if not any(looks_like_director_instruction(b.get(k)) for k in ("title","detail"))]
    removed=len(beats)-len(safe)
    if removed:
        scene["visual_beats"]=safe
    return removed


def validate_timeline_visuals(timeline_payload: dict[str, Any]) -> VisualValidationReport:
    """Validate compiled timeline scenes BEFORE invoking CompositionBuilder or HyperFrames."""
    scenes = list(timeline_payload.get("scenes") or [])
    issues: list[VisualIssue] = []
    total_beats = 0
    gestures: list[str] = []

    for sc in scenes:
        sid = str(sc.get("scene_id") or "unknown")
        tpl = str(sc.get("template") or "")
        dur = float(sc.get("duration_seconds") or 0.0)
        beats = list(sc.get("visual_beats") or [])
        total_beats += len(beats)

        # Record character gestures
        char = sc.get("character") or {}
        g = str(char.get("gesture") or char.get("action") or "").strip()
        if g:
            gestures.append(g)

        # Structured shots bypass legacy scene templates; validate their actual objects.
        raw_shots = sc.get("shots") or []
        if raw_shots:
            try:
                plan = ChapterShotPlan.model_validate({"chapter_id": sid, "shots": raw_shots})
                report = validate_shot_plan(plan)
                for issue in report.issues:
                    issues.append(VisualIssue(issue.severity, issue.category, issue.message, sid))
                if abs(sum(float(s.duration_seconds or 0) for s in plan.shots)-dur)>0.005:
                    issues.append(VisualIssue("critical","shot_duration","Shot durations do not cover scene",sid))
            except ValueError:
                issues.append(VisualIssue("critical","invalid_shot_schema","Malformed structured visual shot",sid))
            continue

        # Prevent imperative camera/director instructions leaking into legacy on-screen fields.
        visible = [sc.get("title"),sc.get("problem_title"),sc.get("solution_title")]
        for beat in beats:
            visible.extend([beat.get("title"),beat.get("detail")])
        for step in sc.get("flow_steps") or []:
            visible.extend([step.get("label"),step.get("description")])
        if any(looks_like_director_instruction(text) for text in visible):
            issues.append(VisualIssue("critical","director_instruction_leak","Internal direction in viewer text",sid))

        # 1. Problem/Solution placeholder & emptiness checks
        if tpl == "problem_solution":
            prob = sc.get("problem_text")
            sol = sc.get("solution_text")
            if _is_placeholder(prob) or _is_placeholder(sol):
                issues.append(VisualIssue(
                    severity="critical",
                    category="placeholder_content",
                    message=(
                        f"Scene '{sid}' (problem_solution) has missing or placeholder "
                        f"problem_text/solution_text."
                    ),
                    scene_id=sid,
                    suggested_action="Generate project-specific problem/solution copy or switch template.",
                ))

        # 2. User flow MUST contain project-specific validated steps
        if tpl == "user_flow":
            steps = list(sc.get("flow_steps") or [])
            if len(steps) < 2:
                issues.append(VisualIssue(
                    severity="critical",
                    category="missing_workflow",
                    message=(
                        f"Scene '{sid}' (user_flow) has fewer than 2 project-specific flow_steps. "
                        "Refusing to substitute a generic web request lifecycle."
                    ),
                    scene_id=sid,
                    suggested_action="Provide evidence-grounded workflow steps matching this repository.",
                ))
            else:
                for idx, st in enumerate(steps):
                    lbl = str(st.get("label") or "").strip()
                    if _is_placeholder(lbl):
                        issues.append(VisualIssue(
                            severity="critical",
                            category="placeholder_content",
                            message=f"Scene '{sid}' flow_steps[{idx}] has placeholder label '{lbl}'.",
                            scene_id=sid,
                            suggested_action="Replace with a concrete, project-specific step label.",
                        ))

        # 3. Code walkthrough provenance & highlight check
        if tpl == "code_walkthrough":
            snippet = sc.get("code_snippet")
            if not snippet or not str(snippet.get("code") or "").strip():
                issues.append(VisualIssue(
                    severity="critical",
                    category="missing_source",
                    message=f"Scene '{sid}' (code_walkthrough) has no pinned source code excerpt.",
                    scene_id=sid,
                    suggested_action="Attach a verified commit-pinned source excerpt or change template.",
                ))

        # 4. Visual beat coverage warning for long scenes
        if dur >= 18.0 and len(beats) < 2:
            issues.append(VisualIssue(
                severity="warning",
                category="visual_beat_coverage",
                message=(
                    f"Scene '{sid}' lasts {dur:.1f}s with only {len(beats)} visual beat(s); "
                    "viewers may experience a static slideshow."
                ),
                scene_id=sid,
                suggested_action="Add 3-5 narration-anchored visual beats (reveals, highlights, gestures).",
            ))

    # 5. Gesture monotony check
    if len(gestures) >= 3:
        most_common, count = Counter(gestures).most_common(1)[0]
        if count / len(gestures) >= 0.75:
            issues.append(VisualIssue(
                severity="warning",
                category="character_monotony",
                message=(
                    f"Character gesture '{most_common}' repeats in {count}/{len(gestures)} scenes. "
                    "Vary teaching gestures to match narration beats."
                ),
                suggested_action="Assign distinct teaching gestures (present, explain, pointRight, think, compare, emphasize, signOff).",
            ))

    critical_count = sum(1 for i in issues if i.severity == "critical")
    warning_count = sum(1 for i in issues if i.severity == "warning")
    return VisualValidationReport(
        scene_count=len(scenes),
        total_visual_beats=total_beats,
        distinct_gestures=sorted(set(gestures)),
        critical_count=critical_count,
        warning_count=warning_count,
        passed=critical_count == 0,
        issues=issues,
    )
