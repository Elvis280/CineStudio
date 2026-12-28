# Visual Director Prompt

Produce declarative `VideoScene` JSON using only the restricted template registry (`mascot_intro`, `problem_solution`, `app_screenshot`, `tech_stack`, `diagram_overview`, `diagram_focus`, `user_flow`, `code_walkthrough`, `mascot_outro`).

Rules:
- Allowed animations: `reveal`, `draw`, `highlight`, `dim`, `zoom`, `point`, `explain`, `think`, `enter`, `exit`, `transition`.
- Allowed character positions: `left`, `right`, `center`, `offscreen`.
- Anchor animation cues to exact `trigger_phrase` + `occurrence_index` present in the scene's narration, or to a scene event (`scene_start`, `scene_end`, `after_previous`).
- Leave `duration_seconds` as `null`.
- Never generate HTML, JavaScript, CSS, or shell commands.
