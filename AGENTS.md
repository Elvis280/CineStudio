# RepoSketch engineering guide

RepoSketch is a local-first educational video generator and interview project.
Prefer readable code and one direct workflow over production-grade features.

## Scope

- Input: public GitHub repository URL and English/Hinglish audio option.
- Output: an actual narrated overview MP4 with captions and evidence.
- Purpose first, then GitDiagram/user flow and connected component groups,
  then technologies and why they matter. Target 4-6 minutes for full overviews.
- One procedural stickman presenter and reusable SVG assets; highlight the node
  or edge mentioned in narration. Preserve the established visual style.
- Support free Groq/Gemini routing, BYOK and the optional local Whisper aligner.

## Architecture

The web and CLI both call VideoOrchestrationService in
backend/orchestration/pipeline.py. Stage-specific prompts and typed responses
are in backend/intelligence/prompts.py and overview_schemas.py. The renderer
consumes data from the compiled timeline, not executable LLM output.
In Docker Compose, the app runs as a 3-service hybrid split (`frontend` nginx
proxy, `api` FastAPI server, and internal `worker` renderer via
`backend/worker_app.py`). Local dev and tests run embedded in one process.

## Constraints

1. Pin GitHub reads to the resolved commit and validate files and source links.
2. Never expose a GitHub token to other providers or persist API keys in jobs.
3. Default to free-only models and provider quota safeguards; paid models require
   explicit user opt-in and confirmation (declining falls back to free models/quotas).
4. Never silently substitute a mock video for a real generation.
5. Treat unverified GitDiagram and static call edges as inferred, not proven.
6. Keep job checkpoints/caches and existing outputs intact when editing.
7. Use parameterized SQLite queries and safe paths; sanitize Mermaid/input.
8. Avoid duplicate engines, unused modes, and unnecessary advanced settings.

Verify changes with Python tests, Node tests, frontend build, and actual local
entry points. See README.md and docs/architecture.md for the current workflow.
