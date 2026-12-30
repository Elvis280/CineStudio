"""Validated JSON shapes for LLM planning, narration and visual direction."""
from __future__ import annotations
from pydantic import BaseModel, Field
from backend.models.shots import AnimationEvent, GraphNodeSpec, GraphEdgeSpec

# Structured schemas for chapter-level live LLM generation
class _PlannedChapter(BaseModel):
    chapter_id: str = Field(..., pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")
    order: int
    title: str
    learning_objective: str
    template: str
    evidence_ids: list[str]
    transition_to_next: str = ""
    preferred_symbols: list[str] = Field(default_factory=list)
    component_ids: list[str] = Field(default_factory=list)


class _GlobalNarrativePlan(BaseModel):
    title: str
    summary: str
    narrative_thread: str
    opening_question: str
    chapters: list[_PlannedChapter]


class _ChapterNarrationDraft(BaseModel):
    narration_paragraphs: list[str] = Field(
        description="2 to 3 natural conversational spoken paragraphs explaining why and how with concrete examples"
    )
    trigger_phrase: str = ""
    evidence_ids: list[str]


class ComponentExplanation(BaseModel):
    component_id: str
    narration: str = Field(min_length=1, description="A concise explanation of the component's role, input, behavior and output when supported.")
    evidence_ids: list[str] = Field(default_factory=list)


class ArchitectureNarrationDraft(BaseModel):
    components: list[ComponentExplanation]


class TechnologyExplanation(BaseModel):
    name: str
    role: str = Field(min_length=1)
    evidence_ids: list[str]


class TechnologyNarrationDraft(BaseModel):
    technologies: list[TechnologyExplanation] = Field(max_length=6)


class _FlowStepPlan(BaseModel):
    label: str = Field(..., description="Short 1-3 word project-specific step name.")
    doodle: str = Field(default="process", description="One of: browser, server, database, cloud, user, document, folder, code, terminal, ai_model, network, api, security, key, container, search, process, pipeline, bug, success.")
    description: str = Field(..., description="Short 3-6 word explanation grounded in the chapter.")
    value_example: str | None = Field(default=None, description="Optional short concrete value or expression, e.g. 'x=2.0' or 'grad=1.0'.")


class _VisualBeatPlan(BaseModel):
    trigger_phrase: str | None = Field(default=None, description="Short phrase appearing verbatim in the chapter narration where this beat fires.")
    start_offset_ratio: float = Field(default=0.25, ge=0.0, le=0.95)
    action: str = Field(default="reveal", description="One of: reveal, highlight, draw, zoom, point, compare, gesture, equation, code_focus.")
    title: str = Field(..., description="Short 2-5 word beat heading.")
    detail: str = Field(..., description="One concise educational visual takeaway (max 14 words).")
    equation: str | None = Field(default=None, description="Optional short formula or code expression if relevant.")
    doodle: str | None = Field(default=None,max_length=48,description="Choose a bundled SVG asset when it helps communicate the idea.")
    highlight_lines: list[int] = Field(default_factory=list, description="For code_walkthrough only: exact line numbers from the excerpt to highlight.")
    target_step_index: int | None = Field(default=None, ge=0, description="For user_flow only: 0-based step index highlighted on this beat.")
    character_gesture: str | None = Field(default=None, description="One of: present, explain, pointRight, think, compare, emphasize, warn, realize, shrug, write, sit.")


class _ChapterVisualPlan(BaseModel):
    character_gesture: str = Field(default="present", description="Primary teaching gesture for this chapter: present, explain, pointRight, think, compare, emphasize, warn, realize, shrug, write.")
    character_expression: str = Field(default="focused", description="One of: neutral, happy, thinking, focused, excited, confident, concerned, satisfied.")
    problem_title: str | None = Field(default=None, description="For problem_solution only: concise title for the problem side.")
    problem_text: str | None = Field(default=None, description="For problem_solution only: concrete project-specific problem sentence (never literal 'Problem').")
    problem_items: list[str] = Field(default_factory=list, description="For problem_solution only: 2-3 concrete bullet points.")
    solution_title: str | None = Field(default=None, description="For problem_solution only: concise title for the solution side.")
    solution_text: str | None = Field(default=None, description="For problem_solution only: concrete project-specific solution sentence (never literal 'Solution').")
    solution_items: list[str] = Field(default_factory=list, description="For problem_solution only: 2-3 concrete bullet points.")
    flow_steps: list[_FlowStepPlan] = Field(default_factory=list, description="For user_flow only: 3-5 project-specific workflow steps matching this repository's real execution.")
    code_highlight_lines: list[int] = Field(default_factory=list, description="For code_walkthrough only: exact line numbers from the provided excerpt.")
    visual_beats: list[_VisualBeatPlan] = Field(default_factory=list, description="3 to 4 meaningful visual state changes synchronized to the narration.")
    graph_nodes: list[GraphNodeSpec] = Field(default_factory=list, description="For user_flow: 2–7 concise actual visual graph nodes, including values for illustrative computations.")
    graph_edges: list[GraphEdgeSpec] = Field(default_factory=list, description="For user_flow: directed edges between declared nodes, retain branching/merging topology.")
    graph_events: list[AnimationEvent] = Field(default_factory=list, description="For user_flow: trace_edge, reverse_trace and update_value events with valid IDs and short values.")
