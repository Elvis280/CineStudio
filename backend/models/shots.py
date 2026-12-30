"""Typed shot-based visual composition, directed graph, and animation schemas.

Explicitly separates:
- spoken narration (audio)
- on-screen text (concise viewer-facing labels/titles/equations ONLY)
- visual object definitions (nodes, edges, shapes, values, code, doodles, tech logos)
- layout policy (full_graph, code_with_graph, full_code, centered_equation, comparison, hero_demo, ...)
- animation events (deterministic GSAP actions targeting validated object IDs)
- character actions & visibility
- camera framing
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


class VisualObjectType(str, Enum):
    TEXT = "text"
    EQUATION = "equation"
    RECT = "rect"
    CIRCLE = "circle"
    NODE = "node"
    EDGE = "edge"
    VALUE = "value"
    CODE = "code"
    DOODLE = "doodle"
    TECH_LOGO = "tech_logo"
    SCREENSHOT = "screenshot"
    CHARACTER = "character"
    HIGHLIGHT = "highlight"
    GROUP = "group"


class ShotLayout(str, Enum):
    FULL_GRAPH = "full_graph"
    CODE_WITH_GRAPH = "code_with_graph"
    FULL_CODE = "full_code"
    CENTERED_EQUATION = "centered_equation"
    COMPARISON = "comparison"
    HERO_DEMO = "hero_demo"
    SPLIT_DEMO = "split_demo"
    TECH_GRID = "tech_grid"
    SCREENSHOT_CLOSEUP = "screenshot_closeup"


class AnimationActionType(str, Enum):
    REVEAL = "reveal"
    DRAW = "draw"
    HIDE = "hide"
    MOVE = "move"
    HIGHLIGHT = "highlight"
    DIM = "dim"
    UPDATE_VALUE = "update_value"
    TRACE_EDGE = "trace_edge"
    REVERSE_TRACE = "reverse_trace"
    REVEAL_EQUATION_TERM = "reveal_equation_term"
    HIGHLIGHT_CODE_LINES = "highlight_code_lines"
    ZOOM_TO = "zoom_to"
    PAN_TO = "pan_to"
    POINT_AT = "point_at"
    GESTURE = "gesture"
    TRANSITION = "transition"


class GraphNodeSpec(BaseModel):
    """A node in a directed graph (scalar value, operation, component, state, or unit)."""

    id: str = Field(..., min_length=1)
    label: str = Field(..., description="Short viewer-facing label (e.g., 'a', '*', 'L', 'Router').")
    node_kind: Literal["value", "op", "component", "state", "output", "input", "concept"] = "concept"
    doodle: str | None = Field(default=None,max_length=48,description="Optional ID from the bundled SVG doodle library.")
    value_text: str | None = Field(default=None, description="Primary value badge, e.g. 'data: 2.0'.")
    secondary_text: str | None = Field(default=None, description="Secondary badge, e.g. 'grad: 0.0'.")
    # Normalized 0..1 coordinates inside the graph viewport (optional; auto-layered DAG if omitted)
    x: float | None = Field(default=None, ge=0.0, le=1.0)
    y: float | None = Field(default=None, ge=0.0, le=1.0)
    color_role: Literal["neutral", "input", "op", "output", "accent", "danger", "success"] = "neutral"
    group_id: str | None = None
    initial_visible: bool = False


class GraphEdgeSpec(BaseModel):
    """A directed edge preserving real branching/merging graph topology."""

    id: str = Field(..., min_length=1)
    from_id: str = Field(..., min_length=1)
    to_id: str = Field(..., min_length=1)
    label: str | None = None
    initial_visible: bool = False
    is_inferred: bool = False


class VisualObject(BaseModel):
    """Declarative non-executable visual primitive placed inside a shot."""

    id: str = Field(..., min_length=1)
    type: VisualObjectType
    text: str | None = Field(default=None, description="Short viewer-facing text/equation ONLY — never director prose.")
    # Normalized position/size (0..1) relative to the shot content area
    x: float | None = Field(default=None, ge=0.0, le=1.0)
    y: float | None = Field(default=None, ge=0.0, le=1.0)
    w: float | None = Field(default=None, ge=0.0, le=1.0)
    h: float | None = Field(default=None, ge=0.0, le=1.0)
    color_role: str = "neutral"
    initial_visible: bool = False
    asset_name: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class AnimationEvent(BaseModel):
    """Deterministic timeline operation targeting a validated object, node, edge, or character."""

    id: str = Field(..., min_length=1)
    action: AnimationActionType
    target_id: str = Field(..., min_length=1)
    trigger_phrase: str | None = None
    spoken_trigger_phrase: str | None = None
    offset_ratio: float = Field(default=0.0, ge=0.0, le=1.0)
    time_seconds: float | None = Field(default=None, ge=0.0)
    duration_seconds: float = Field(default=0.55, ge=0.1, le=5.0)
    # Action-specific typed payloads (no executable JS/HTML)
    new_value: str | None = Field(default=None, description="For update_value: new primary text or value badge.")
    new_secondary_value: str | None = Field(default=None, description="For update_value: new secondary badge (e.g. grad).")
    pulse_label: str | None = Field(default=None, description="For trace_edge/reverse_trace: moving token label (e.g. '-6.0' or '+1.0').")
    highlight_lines: list[int] = Field(default_factory=list, description="For highlight_code_lines: exact 1-based line numbers.")
    gesture: str | None = Field(default=None, description="For gesture: stickman pose preset name.")
    zoom: float | None = Field(default=None, ge=0.6, le=2.2)
    pan_x: float | None = None
    pan_y: float | None = None
    to_x: float | None = Field(default=None, ge=0.0, le=1.0)
    to_y: float | None = Field(default=None, ge=0.0, le=1.0)


class ShotCamera(BaseModel):
    zoom: float = Field(default=1.0, ge=0.6, le=2.2)
    focus_target_id: str | None = None


class ShotCharacter(BaseModel):
    visible: bool = False
    position: Literal["left", "right", "center", "offscreen"] = "left"
    gesture: str = "present"
    expression: str = "focused"


class VisualShot(BaseModel):
    """A single purposeful visual shot within a chapter."""

    shot_id: str = Field(..., min_length=1)
    title: str = Field(..., description="Short viewer-facing shot title (2-6 words).")
    subtitle: str | None = Field(default=None, description="Optional short provenance label (e.g. file path or commit).")
    educational_purpose: str = Field(..., description="Internal purpose (NOT rendered as on-screen text).")
    provenance: Literal["verified_source", "documented_example", "illustrative_example", "static_approximation"] = "illustrative_example"
    layout: ShotLayout
    start_ratio: float = Field(default=0.0, ge=0.0, le=1.0)
    end_ratio: float = Field(default=1.0, ge=0.0, le=1.0)
    start_seconds: float | None = Field(default=None, ge=0.0)
    duration_seconds: float | None = Field(default=None, gt=0.0)
    trigger_phrase: str | None = None
    spoken_trigger_phrase: str | None = None
    equation_terms: list[str] = Field(default_factory=list, description="For centered_equation: ordered terms revealed progressively.")
    nodes: list[GraphNodeSpec] = Field(default_factory=list)
    edges: list[GraphEdgeSpec] = Field(default_factory=list)
    objects: list[VisualObject] = Field(default_factory=list)
    animations: list[AnimationEvent] = Field(default_factory=list)
    character: ShotCharacter = Field(default_factory=ShotCharacter)
    camera: ShotCamera = Field(default_factory=ShotCamera)
    code_snippet: dict[str, Any] | None = None
    transition: Literal["cut", "fade", "slide"] = "fade"


class ChapterShotPlan(BaseModel):
    """Multi-shot visual plan produced by the production ShotDirector."""

    chapter_id: str
    shots: list[VisualShot] = Field(..., min_length=1)
