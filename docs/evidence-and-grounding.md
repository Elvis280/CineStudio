# Evidence Registry and Grounding Model

Defined in `backend/models/evidence.py` and constructed in `backend/intelligence/context_builder.py`.

## Evidence Classifications (`EvidenceKind`)

- `directly_observed_source` — excerpts retrieved directly from the indexed commit SHA or AST-confirmed imports.
- `declared_dependency` — manifest entries (`pyproject.toml`, `package.json`, etc.).
- `documentation_statement` — repository description or README excerpts.
- `gitdiagram_inferred` — components/connections from hosted GitDiagram. Always preserves `version_status = "unknown"` when no commit SHA is reported.
- `user_imported_architecture` — manually imported Mermaid or structured metadata.
- `unresolved_claim` — unverified source path references or open questions.

## Security & Untrusted Input Rules

- Repository source files, README contents, and GitDiagram responses are treated strictly as **untrusted data**, never as LLM instructions.
- `storyboard_validator.py` rejects `<script>`, `<style>`, `javascript:`, inline event handlers (`onclick=`, etc.), and `eval(...)` inside narration and visual elements.
- Structural validation confirms schema, reference, and trigger integrity; it is **not** a guarantee of semantic factual truth. Unresolved factual questions are preserved alongside every storyboard.
