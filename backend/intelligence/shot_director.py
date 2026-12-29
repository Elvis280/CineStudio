"""Production Shot-Based Visual Director using the configured LLMRouter.

Converts repository evidence + narration into validated ChapterShotPlan JSON
containing real visual objects, directed graphs, equations, code highlights,
and deterministic animation events — NEVER viewer-facing director prose.
"""

from __future__ import annotations

from typing import Any

from backend.intelligence.router import LLMRouter
from backend.intelligence.shot_validator import ShotValidationReport, validate_shot_plan
from backend.intelligence.usage_tracker import UsageTracker
from backend.models.shots import ChapterShotPlan


SHOT_DIRECTOR_SYSTEM_PROMPT = """You are RepoSketch's dynamic shot-based visual director.
Answer ONE question: "What does the viewer need to SEE HAPPEN to understand this narration?"

STRICT RULES:
1. Output real structured visual objects (directed graph nodes & edges, values, equations, code highlights) and animation events.
2. NEVER write internal visual instructions as viewer-facing text!
   - BAD title/text: "Show a single neuron as a node", "Highlight backward arrows", "Contrast with tensors".
   - GOOD title/text: "Forward & Backward Graph", "a = 2.0", "grad = -3.0", "y = a * b + c".
3. Use branching directed graphs (nodes + edges) whenever explaining computations, dependencies, data flow, or architecture.
4. Animate graphs progressively:
   - reveal nodes -> draw edges -> trace_edge (forward with pulse_label) -> update_value (data) -> reverse_trace (backward with gradient pulse_label) -> update_value (grad).
5. Every edge.from_id and edge.to_id MUST match a declared node.id.
6. Every animation.target_id MUST match a declared node.id, edge.id, object.id, 'code', 'graph', 'camera', or 'character'.
7. trace_edge and reverse_trace MUST target an edge.id.
8. Verify arithmetic and gradient values carefully for illustrative math examples.
9. Prefer diverse layouts across shots (full_graph, code_with_graph, centered_equation, comparison, hero_demo).
10. Set character.visible=false on full_graph, code_with_graph, full_code, and centered_equation so the entire 1920x1080 canvas teaches clearly.
"""


async def direct_chapter_shots(
    *,
    router: LLMRouter,
    usage_tracker: UsageTracker,
    chapter_id: str,
    repository: str,
    narration_text: str,
    learning_objective: str,
    code_excerpt: dict[str, Any] | None = None,
    requested_shots: int = 2,
    extra_guidance: str = "",
) -> tuple[ChapterShotPlan, ShotValidationReport, str, str]:
    """Generate and validate a multi-shot visual plan via the production LLMRouter."""
    user_payload: dict[str, Any] = {
        "repository": repository,
        "chapter_id": chapter_id,
        "learning_objective": learning_objective,
        "narration_text": narration_text,
        "requested_shots": requested_shots,
        "code_excerpt": code_excerpt,
    }
    if extra_guidance:
        user_payload["guidance"] = extra_guidance

    routed = await router.route_structured(
        task_type="visual_direction",
        chapter_id=chapter_id,
        system_prompt=SHOT_DIRECTOR_SYSTEM_PROMPT,
        user_payload=user_payload,
        response_model=ChapterShotPlan,
        usage_tracker=usage_tracker,
    )
    plan = routed.result.data
    # Attach exact pinned code_snippet verbatim if requested by a code shot (never trust LLM-retyped source!)
    if code_excerpt:
        for shot in plan.shots:
            if shot.layout.value in {"code_with_graph", "full_code"}:
                shot.code_snippet = dict(code_excerpt)
    report = validate_shot_plan(plan)
    return plan, report, routed.result.provider_name, routed.result.model_name
