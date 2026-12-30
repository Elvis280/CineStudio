"""Typed storyboard, chapter, scene, animation, and narration schemas."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from backend.models.narration import NarrationLanguage
from pydantic import BaseModel, Field

from backend.models.evidence import EvidenceReference
from backend.models.shots import VisualShot
from backend.models.repository import RepositoryIdentity


class SceneTemplate(str, Enum):
    """Restricted template registry for visual direction (no executable markup)."""

    MASCOT_INTRO = "mascot_intro"
    PROBLEM_SOLUTION = "problem_solution"
    APP_SCREENSHOT = "app_screenshot"
    TECH_STACK = "tech_stack"
    DIAGRAM_OVERVIEW = "diagram_overview"
    DIAGRAM_FOCUS = "diagram_focus"
    USER_FLOW = "user_flow"
    CODE_WALKTHROUGH = "code_walkthrough"
    MASCOT_OUTRO = "mascot_outro"


class AnimationAction(str, Enum):
    """Allowed animation cue vocabulary for future renderers."""

    REVEAL = "reveal"
    DRAW = "draw"
    HIGHLIGHT = "highlight"
    DIM = "dim"
    ZOOM = "zoom"
    POINT = "point"
    EXPLAIN = "explain"
    THINK = "think"
    ENTER = "enter"
    EXIT = "exit"
    TRANSITION = "transition"


class CharacterPosition(str, Enum):
    """Allowed mascot placement positions independent of mascot artwork/rigging."""

    LEFT = "left"
    RIGHT = "right"
    CENTER = "center"
    OFFSCREEN = "offscreen"


class AssetStatus(str, Enum):
    """Whether an asset is available or still unresolved."""

    AVAILABLE = "available"
    UNRESOLVED = "unresolved"
    NOT_APPLICABLE = "not_applicable"


class AssetReference(BaseModel):
    """Reference to an external visual or architecture asset (e.g., screenshot, diagram)."""

    asset_id: str
    asset_type: str  # architecture_diagram | screenshot | code_snippet | icon | diagram_component
    status: AssetStatus = AssetStatus.UNRESOLVED
    source_id: str | None = None
    path: str | None = None
    description: str
    metadata: dict[str, Any] = Field(default_factory=dict)


class VisualElement(BaseModel):
    """Declarative non-executable visual element placed in a scene template."""

    element_id: str
    element_type: str  # title | bullet | tech_badge | component_node | edge | code_block | screenshot_slot | diagram
    content: str
    target_ref: str | None = None  # e.g., component ID, asset ID, or source path
    properties: dict[str, Any] = Field(default_factory=dict)


class CharacterInstruction(BaseModel):
    """Mascot-agnostic staging instruction for a scene."""

    position: CharacterPosition = CharacterPosition.LEFT
    action: AnimationAction = AnimationAction.EXPLAIN
    target_element_id: str | None = None
    expression: str | None = None


class AnimationCue(BaseModel):
    """Timeline trigger anchored to a narration phrase (+ occurrence index) or scene event."""

    cue_id: str
    action: AnimationAction
    target_id: str
    trigger_phrase: str | None = None
    spoken_trigger_phrase: str | None = None
    occurrence_index: int = Field(default=0, ge=0)
    scene_event: str | None = None  # scene_start | scene_end | after_previous
    duration_hint_ms: int | None = Field(default=None, ge=100, le=30_000)


class NarrationSegment(BaseModel):
    """A single grounded spoken segment within a scene."""

    segment_id: str
    text: str  # canonical English display script
    spoken_text: str | None = None  # optional localized voiceover only
    evidence_ids: list[str] = Field(default_factory=list)
    uncertainty_note: str | None = None


class VisualBeat(BaseModel):
    """A timed, meaningful visual state change within a scene."""

    beat_id: str
    trigger_phrase: str | None = None
    spoken_trigger_phrase: str | None = None
    start_offset_ratio: float | None = Field(default=None, ge=0.0, le=1.0)
    action: str = "reveal"  # reveal | highlight | draw | zoom | point | compare | gesture | equation | code_focus
    target_id: str | None = None
    title: str | None = None
    detail: str | None = None
    equation: str | None = None
    doodle: str | None = Field(default=None,max_length=48)
    highlight_lines: list[int] = Field(default_factory=list)
    target_step_index: int | None = Field(default=None, ge=0)
    character_gesture: str | None = None
    character_expression: str | None = None
    character_position: CharacterPosition | None = None
    show_mascot: bool | None = None
    properties: dict[str, Any] = Field(default_factory=dict)


class VideoScene(BaseModel):
    """A single scene within a chapter. Actual duration stays unset until audio synthesis."""

    scene_id: str
    chapter_id: str
    template: SceneTemplate
    title: str
    narration: list[NarrationSegment] = Field(default_factory=list)
    evidence_references: list[EvidenceReference] = Field(default_factory=list)
    visual_elements: list[VisualElement] = Field(default_factory=list)
    visual_beats: list[VisualBeat] = Field(default_factory=list)
    shots: list[VisualShot] = Field(default_factory=list)
    intro_padding_seconds: float = Field(default=0.28, ge=0, le=3)
    outro_padding_seconds: float = Field(default=0.42, ge=0, le=3)
    problem_text: str | None = None
    solution_text: str | None = None
    problem_title: str | None = None
    solution_title: str | None = None
    problem_items: list[str] = Field(default_factory=list)
    solution_items: list[str] = Field(default_factory=list)
    flow_steps: list[dict[str, Any]] = Field(default_factory=list)
    code_highlight_lines: list[int] = Field(default_factory=list)
    character: CharacterInstruction = Field(default_factory=CharacterInstruction)
    animation_cues: list[AnimationCue] = Field(default_factory=list)
    component_ids: list[str] = Field(default_factory=list)
    asset_requests: list[AssetReference] = Field(default_factory=list)
    duration_seconds: float | None = Field(
        default=None,
        description="Remains unset (None) until Edge TTS audio synthesis determines real duration.",
    )

    @property
    def full_narration_text(self) -> str:
        return " ".join(seg.text for seg in self.narration if seg.text)

    @property
    def full_spoken_narration_text(self) -> str:
        return " ".join(seg.spoken_text or seg.text for seg in self.narration if seg.text or seg.spoken_text)


class VideoChapter(BaseModel):
    """An ordered educational chapter containing validated scenes."""

    chapter_id: str
    order: int = Field(..., ge=1)
    title: str
    learning_objective: str
    explanation_scope: str
    component_ids: list[str] = Field(default_factory=list)
    required_evidence_ids: list[str] = Field(default_factory=list)
    suggested_templates: list[SceneTemplate] = Field(default_factory=list)
    scenes: list[VideoScene] = Field(default_factory=list)


class PlannedChapter(BaseModel):
    """Output item produced by the educational chapter planner."""

    chapter_id: str
    order: int = Field(..., ge=1)
    title: str
    learning_objective: str
    explanation_scope: str
    component_ids: list[str] = Field(default_factory=list)
    required_evidence_ids: list[str] = Field(default_factory=list)
    suggested_templates: list[SceneTemplate] = Field(default_factory=list)


class ChapterPlan(BaseModel):
    """Ordered plan of chapters before script and visual generation."""

    mode: str
    repository_category: str
    rationale: str
    chapters: list[PlannedChapter] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class VideoStoryboard(BaseModel):
    """Complete renderer-ready, validated storyboard JSON artifact."""

    storyboard_id: str
    narration_language: NarrationLanguage = "english"
    identity: RepositoryIdentity
    commit_sha: str
    mode: str
    selected_component_id: str | None = None
    repository_category: str
    title: str
    summary: str
    provider_name: str
    model_name: str
    is_mock: bool = False
    prompt_version: str
    architecture_artifact_id: str | None = None
    architecture_version_status: str = "unknown"
    chapters: list[VideoChapter] = Field(default_factory=list)
    unresolved_questions: list[str] = Field(default_factory=list)
    unresolved_assets: list[AssetReference] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    evidence_ids_used: list[str] = Field(default_factory=list)
    total_duration_seconds: float | None = Field(
        default=None,
        description="Unset until actual narration audio is synthesized.",
    )
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
