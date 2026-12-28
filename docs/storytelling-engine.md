# Storytelling Engine (Milestone 3)

The storytelling engine converts a persisted `RepositoryProfile`, `KnowledgeGraph`, and optional `ArchitectureArtifact` into a validated, renderer-ready `VideoStoryboard` JSON artifact.

## Pipeline Stages

1. **Repository Classification** (`backend/intelligence/repository_classifier.py`)
   - Deterministically classifies repos (`web_application`, `mobile_application`, `api_service`, `cli_tool`, `library_or_framework`, `machine_learning_project`, `developer_tooling`, `infrastructure`, `other_or_unknown`).
   - Frameworks/libraries (like `pallets/flask`) are marked `has_deployed_app_evidence = false` even when they link to documentation sites.
2. **Bounded Source Retrieval** (`backend/intelligence/source_retriever.py`)
   - Reuses `GitHubClient` pinned to `profile.commit_sha` within `MAX_SOURCE_FILES_PER_GENERATION` and byte caps.
3. **Bounded Context Builder & Evidence Registry** (`backend/intelligence/context_builder.py`)
   - Supports `OVERVIEW` and `COMPONENT_DEEP_DIVE` modes.
   - Excludes `example_or_demo` / `testing` / `documentation` dependencies from `core_technologies`.
   - Tracks `context_fingerprint`, `architecture_fingerprint`, and `unresolved_questions`.
4. **Chapter Planner** (`backend/intelligence/chapter_planner.py`)
   - Produces an ordered `ChapterPlan` adapted to the repository category and available architecture.
5. **Script Generator & Visual Director** (`script_generator.py`, `visual_director.py`)
   - Generates scene-by-scene narration and declarative visual elements using the restricted template registry.
   - Downgrades unavailable `diagram_*` scenes and omits unbacked `app_screenshot` scenes.
6. **Storyboard Validator** (`backend/intelligence/storyboard_validator.py`)
   - Verifies unique IDs, valid templates, evidence IDs, component IDs, animation actions/positions/targets, trigger phrase occurrences, unresolved screenshot assets, and blocks executable HTML/JS/CSS patterns.
7. **Persistence & Caching** (`backend/storage/database.py`)
   - Stores records idempotently in `storyboard_generations` keyed by repository commit, mode, component ID, provider/model, prompt version, and context fingerprint. **Never persists API keys.**

## Execution Model

`POST /api/repositories/{owner}/{repo}/storyboards` runs synchronously within bounded `MAX_GENERATION_SECONDS` and `MAX_LLM_CALLS_PER_GENERATION` budgets (no Celery/Redis required).

## Provider Configuration

- `LLM_PROVIDER=router` (recommended, configured in `config/llm_providers.yaml`): routes `chapter_planning`, `scriptwriting`, and `visual_direction` across Groq, Gemini, and optional local OpenAI-compatible providers with rate-limit fallback, token accounting, and resumable checkpoints. See [llm-routing.md](llm-routing.md).
- `LLM_PROVIDER=disabled`: returns `503` explicitly rather than guessing or falling back to mock output.
- `LLM_PROVIDER=mock`: deterministic mock provider clearly flagged with `is_mock = true`.
- `LLM_PROVIDER=openai_compatible`: legacy single-provider mode using `POST {LLM_BASE_URL}/chat/completions` with `LLM_MODEL` and optional `LLM_API_KEY`. Never sends `GITHUB_TOKEN`.
