# RepoSketch — Engineering Guide (`AGENTS.md`)

## Product Vision & Scope

RepoSketch converts public GitHub repositories into narrated educational videos using a recurring professional doodle mascot.

- Default overview video: project purpose, technology stack, major features, GitDiagram architecture, and primary flows.
- Persistent knowledge graph enables on-demand component-specific videos.
- Complete course generation is deferred. Video duration is adaptive.
- Planned future integrations: HyperFrames, GSAP, Edge TTS, optional Whisper, Playwright, FFmpeg.

## Implemented Milestones

### Milestone 1 — Repository Ingestion
- Strict public GitHub URL validation & normalization (`backend/ingestion/url_parser.py`).
- Async GitHub REST API client pinned to resolved commit SHA (`backend/ingestion/github_client.py`).
- File filtering & download budget enforcement (`backend/ingestion/file_filter.py`).
- Deterministic parser-based technology detection (`backend/analysis/technology_detector.py`).
- SQLite persistence (`backend/storage/database.py`).

### Milestone 2 — GitDiagram Integration & Persistent Knowledge Graph
- Verified read-only GitDiagram MCP + Markdown client (`backend/architecture/gitdiagram_client.py`), never sending `GITHUB_TOKEN`.
- Manual architecture import & untrusted Mermaid sanitization (`backend/architecture/manual_provider.py`, `backend/architecture/markdown_parser.py`).
- Source-reference validation against indexed repository files.
- Contextual technology classification (`core_runtime`, `development`, `testing`, `example_or_demo`, `documentation`, `build_or_deployment`).
- NetworkX `MultiDiGraph` builder, queries, pagination, and validator (`backend/graph/`).

### Milestone 3 — Evidence-Grounded Storytelling & Storyboard Generation
- Async `LLMProvider` abstraction (`backend/intelligence/provider.py`) with `MockLLMProvider` (`is_mock=True`) and `OpenAICompatibleProvider` (never sends `GITHUB_TOKEN`, never silently falls back to mock).
- Evidence-based repository classifier (`backend/intelligence/repository_classifier.py`).
- Bounded commit-pinned source retriever (`backend/intelligence/source_retriever.py`) and context builder + normalized `EvidenceRegistry` (`backend/intelligence/context_builder.py`).
- Chapter planner, script generator, visual director, and strict storyboard validator (`backend/intelligence/`).
- Idempotent SQLite persistence (`storyboard_generations`, never stores API keys).
- FastAPI generation endpoints (`backend/api/generation.py`).

### Milestone 3.1 — Multi-Provider LLM Routing
- YAML-configured provider registry & task router (`config/llm_providers.yaml`, `backend/intelligence/provider_registry.py`, `backend/intelligence/router.py`).
- Groq (`openai/gpt-oss-20b`, strict JSON Schema) and Gemini (`GEMINI_MODEL`, OpenAI-compatible endpoint) adapters reusing `OpenAICompatibleProvider`.
- Independent per-provider sliding-window rate limiter, bounded retry/backoff policy, token accounting (`llm_usage_records`), and secret redaction.
- Separate `chapter_planning`, `scriptwriting`, and `visual_direction` task stages with resumable SQLite checkpoints (`generation_checkpoints`) and `POST /api/storyboards/{storyboard_id}/resume`.

Explicitly deferred:
- Video rendering / HyperFrames / GSAP animation / mascot rigging / Edge TTS / FFmpeg / Playwright capture
- Complete course generation
- Frontend UI

## Engineering Constraints

1. **Never fetch arbitrary user-supplied URLs.**
2. **Never expose `GITHUB_TOKEN` to GitDiagram or LLM providers.**
3. **Never persist `LLM_API_KEY` or other secrets in SQLite.**
4. **Never silently substitute mock output when a real LLM provider fails or is unconfigured.**
5. **Pin GitHub reads to the resolved commit SHA** and track architecture provider versions separately.
6. **Mark unverified GitDiagram commit versions as `unknown`**.
7. **Never allow the LLM to emit executable HTML, JavaScript, CSS, or shell commands.**
8. **Parameterized SQL only** and always close SQLite connections cleanly via context manager.
9. **Leave `renderer/` untouched** during backend milestones unless explicitly requested.
