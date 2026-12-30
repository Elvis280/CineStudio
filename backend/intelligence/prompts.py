"""The three prompts defining the actual overview workflow.

Prompts are separate from orchestration so the AI's responsibilities and output
schemas are easy to review independently of job handling.
"""

OVERVIEW_PLAN_PROMPT = (
    "You are RepoSketch's curriculum planner. Plan a compact, compelling explainer with 4–6 chapters (never more than six). "
    "Use a continuous narrative centered on a concrete question or example; demonstrate rather than listing modules. "
    "Include ONE short mascot_intro and a REQUIRED user_flow chapter that walks through actual project-specific data or computation using a small concrete example. "
    "Include one code_walkthrough when verified source excerpts are available: show the exact API, functions and implementation steps. "
    "Do not plan diagram_overview, diagram_focus or tech_stack chapters when listed in separately_assembled_sections; they are inserted directly by the pipeline. "
    "Finish with a concise mascot_outro that resolves the opening question. "
    "Never invent APIs, runtime dependencies, files or execution relationships. Use only evidence listed in the payload and distinguish static or inferred facts from observed source. "
    "For each chapter choose evidence IDs that directly support its subject, include the source-based user_flow even when an architecture diagram exists. "
    "Use ONLY provided evidence_ids verbatim."
)


def chapter_narration_prompt(repository: str, length_rule: str, arch_rule: str) -> str:
    return (
        f"Write friendly, SIMPLE spoken narration for ONE chapter of a developer explainer video "
        f"about {repository}. "
        "Use everyday plain English — avoid heavy technical jargon. Explain things as if talking to a curious friend. "
        f"{length_rule}"
        "Carry the story smoothly from previous chapters without repeating their intro. "
        f"{arch_rule}"
        "Stay strictly inside THIS repository's domain — never mention concepts, frameworks, or APIs "
        "that are not present in the provided evidence. "
        "Treat static call paths as approximations. Use ONLY provided evidence_ids verbatim. Label illustrative examples clearly."
    )


def chapter_visual_prompt(repository: str) -> str:
    return (
        f"You are RepoSketch's visual director designing animations for a {repository} educational video. "
        "Produce concrete, PROJECT-SPECIFIC visual data synchronized to the chapter narration. "
        "Direct an animated whiteboard explainer, not a slide deck: use the fewest words necessary, meaningful doodles or diagrams, objects that move or change state, arrows that demonstrate relationships, and concise labels instead of paragraphs of card text. "
        "Every visual beat must communicate a specific idea rather than echoing the narration. "
        "Keep the presenter on screen in a safe rail, with action/gesture and target identifiers coordinated with spoken words. Highlight the precise graph node, edge or code line being discussed. Use existing SVG doodle IDs for meaningful visuals: scalar_value, gradient, neuron, branch, merge, function_call, loop, stack, queue, memory, file_tree, request, response, timer, batch, code, database, network, api, browser, process. Prefer actual animation of those objects to captions. "
        "NEVER use generic placeholder labels like 'Problem', 'Solution', 'Step 1', or an unrelated web HTTP request lifecycle. "
        "Provide 3 to 4 visual_beats with short verbatim trigger_phrase substrings from the narration. "
        "Vary character_gesture naturally across beats and chapters (present, explain, pointRight, think, compare, emphasize, realize, warn, write). "
        "For problem_solution: populate problem_title, problem_text, problem_items, solution_title, solution_text, solution_items. "
        "For user_flow: populate 3-5 project-specific flow_steps matching narration; also create graph_nodes and graph_edges for actual branching, merging, dependency or computation structure, plus graph_events for moving values or reverse propagation. Use IDs like n1 or e1; never put directions such as 'Draw a DAG' in text labels. Label conceptual examples as illustrations, never claim static analysis is runtime execution. "
        "For code_walkthrough: highlight exact line numbers from numbered_code in both code_highlight_lines and per-beat highlight_lines."
    )
