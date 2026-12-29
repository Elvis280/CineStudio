# Educational Quality & Adaptive Storytelling (`docs/educational-quality.md`)

Implemented in `backend/intelligence/learning_objectives.py` and `backend/intelligence/quality_evaluator.py`.

## Adaptive Objectives & Chapter Plans
- `plan_educational_objectives()` emits explicit viewer learning objectives tailored to `repository_category` and available evidence.
- `select_adaptive_chapters()` avoids cookie-cutter sequences:
  - **`library_or_framework` (e.g., `pallets/flask`):** hook → problem/solution → tech stack → architecture → focus → execution flow → pinned `code_walkthrough` → summary (no forced app screenshot).
  - **`web_application` (e.g., `excalidraw/excalidraw`):** hook → problem/solution → live `app_screenshot` → user journey → tech stack → architecture (when available) → summary.

## Deterministic Quality Evaluation
`evaluate_storyboard_quality()` returns a `QualityReport` with structured `QualityIssue` items (`critical`, `warning`, `info`):
- Verifies every narration segment's `evidence_ids` against known evidence IDs.
- Flags `code_walkthrough` scenes lacking verified pinned source excerpts (`critical`).
- Flags substantive uncited segments (`warning`), repeated scene openings (`warning`), dense cue counts (`>8`, `warning`), and promotional phrasing (`info`).
- Produces `chapters_needing_revision` so weak chapters can be revised individually without regenerating the entire storyboard.

## Fail-Closed Arbitrary Screenshot Policy
`ALLOW_ARBITRARY_PUBLIC_CAPTURE` and `EGRESS_PROXY_VERIFIED` both default to `false` in `backend/config.py`. Arbitrary user-supplied URL capture is blocked unless network-level egress/DNS-rebinding protection is explicitly configured and verified.
