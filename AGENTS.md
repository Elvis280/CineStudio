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

### Milestone 4 — Character Animation & HyperFrames Rendering Foundation
- Cleaned rig metadata (`manifest.json`, `parts_rig.json`) removing obsolete `rig/parts/` references and built normalized `renderer/assets/character/rig/asset_registry.json` (`61` validated assets).
- Modular deterministic GSAP character engine under `renderer/src/`: `CharacterAssetRegistry`, `PoseController`, `ExpressionController`, `MouthController`, `CharacterController`, reusable animations/transitions/annotations, timeline/loader/renderer helpers, and intro/outro templates.
- `1920×1080` `24s` HyperFrames demo composition (`renderer/compositions/character-demo/index.html`) demonstrating entrance, presenting, sequential diagram nodes, pointing + highlight, thinking pause, full-head talking-head mouth animation, and farewell.
- Node.js unit test suite (`renderer/tests/characterEngine.test.mjs`).

### Milestone 5 — Audio Synthesis & Narration Synchronization
- Fixed Milestone 4 visual issues: cleaned thin cyan sliver from `renderer/assets/character/poses/08_think.webp` (original backed up under `_originals/`), bundled local GSAP `3.14.2` (`renderer/vendor/gsap.min.js`) with zero CDN calls, and arched the `character-demo` pointer arrow above `STEP 01`.
- Adopted pure native SVG doodle stick-figure mascot **VIsEl** (`renderer/assets/character/visel_rig.svg`, `800×1200`, diagonal pencil-hatched hair pattern, exact `data-pivot` coordinates) controlled by `renderer/src/character/VectorMascot.js`.
- Implemented audio synthesis and synchronization backend under `backend/audio/`: `AudioProvider` + optional `AlignmentProvider` (Whisper interface), `EdgeTTSProvider` (`boundary="WordBoundary"`), FFprobe duration measurement (`audio_processor.py`), technical pronunciation normalizer preserving phrase mappings (`pronunciation.py`), word-timing & speech-interval normalization (`timing.py`), SRT/WebVTT/JSON subtitle builder (`subtitles.py`), deterministic approximate mouth event scheduler (`visemes.py`), phrase-triggered cue resolution & adaptive scene durations (`synchronization.py`), and cached `AudioService`.
- Persisted `audio_artifacts` and `video_timelines` in SQLite (`backend/storage/database.py`) and exposed FastAPI endpoints under `backend/api/audio.py` (`POST/GET /api/storyboards/{id}/audio`, `GET /api/storyboards/{id}/timeline`, `GET /api/storyboards/{id}/scenes/{scene_id}/timing`).
- Built narrated demo composition (`renderer/compositions/narrated-demo/index.html`) rendered to `outputs/narrated_demo.mp4` (`1920×1080`, `30fps`, adaptive duration from measured Edge TTS narration) with synchronized subtitles and mouth animation.

### Milestone 6 — Educational Visual Engine & Dynamic Scene Templates
- Fixed original-text subtitle projection (`backend/audio/subtitles.py` `project_timings_to_original_text()`) so captions display `HTTP`, `WSGI`, `APIs`, `URL`, etc. instead of phonetic TTS spellings.
- Resolved HyperFrames `reference_background: unsupported_non_solid` and CSS CDATA lint errors by keeping `#stage` background solid (`#faf7ed`) with a child `.rs-bg-dot-grid` layer.
- Created shared design system (`renderer/src/design/designSystem.js`, `designTokens.css`) and deterministic seeded sketch drawing helper (`renderer/src/animations/sketchDraw.js`).
- Added local doodle SVG library (`renderer/assets/doodles/`, 20 semantic SVGs + `generic_fallback.svg`, `DoodleRegistry.js`) and local CC0 Simple Icons technology logo library (`renderer/assets/technology/`, 24 entries + `NOTICE.md`, `TechnologyLogoRegistry.js`).
- Implemented offline untrusted Mermaid sanitizer, parser, explicit `comp:*` ↔ `node_*` component mapper, bounding-box layout engine, and camera zoom/pan calculator (`renderer/src/diagrams/mermaidSanitizer.js`, `DiagramRenderer.js`).
- Built all 9 reusable scene templates (`SceneTemplateRegistry.js`) and dynamic multi-scene builder (`CompositionBuilder.js`), verified with `17` passing JS tests and `85` passing Python tests.

### Milestone 6.1 — Procedural Stickman Character Engine
- Built procedural SVG stickman engine under `renderer/src/character/`: `StickmanRig.js`, `StickmanIK.js` (analytical two-bone IK with safe clamping), `StickmanExpressions.js` (10 expressions), `StickmanMouthController.js` (8 mouth shapes), `StickmanAnimations.js` (19 teaching gesture definitions), `StickmanCharacter.js` (props + unified API), and `CharacterFactory.js` (`character_style: "stickman"` default, `"detailed_mascot"` preserved).
- Integrated `characterStyle` into `CompositionBuilder.js` (default `'stickman'`), emitting zero CDATA blocks and explicit `svgOrigin` pivots on every rotation tween.
- Added `renderer/tests/stickmanEngine.test.mjs` (`22` total passing JS tests, `85` passing Python tests) and `docs/stickman-engine.md`.
- Built and rendered `renderer/compositions/stickman-demo/index.html` → `outputs/stickman_demo.mp4` (`1920×1080`, `30fps`, narrated Flask demo with IK pointing, walking, real GitDiagram focus, expressions, blinking, and sign-off).

### Milestone 7 — Application Discovery & Secure Screenshot Capture
- Added typed schemas (`backend/models/application.py`), SQLite persistence (`screenshot_artifacts`), and configuration settings (`SCREENSHOT_CACHE_DIR`, `SCREENSHOT_TIMEOUT_SECONDS`, `SCREENSHOT_MAX_AGE_HOURS`, `SCREENSHOT_MAX_PAGES`).
- Implemented strict public egress security policy (`backend/capture/security.py`) blocking non-HTTP/HTTPS schemes, credential-bearing URLs, localhost, private/RFC1918/CGNAT/link-local/reserved/cloud-metadata IPv4/IPv6 ranges, DNS rebinding resolutions, and non-public subresources.
- Built application URL discovery/classification/ranking (`backend/capture/discovery.py`), heuristic quality checks (`backend/capture/quality.py` — never bypassing auth, CAPTCHA, or consent banners), isolated Playwright Chromium backend (`backend/capture/playwright_capture.py`) with normalized `0..1` region coordinates, cached `ScreenshotCaptureService`, and FastAPI endpoints (`backend/api/capture.py`).
- Enhanced `app_screenshot` in `renderer/src/templates/SceneTemplateRegistry.js` with normalized region highlighting and `deployment_version_status` provenance labels.
- Verified with `103` passing Python tests (`tests/test_capture.py` added) and `22` passing JavaScript tests.

### Milestone 8 — Intelligent Storytelling, Evidence Retrieval & Educational Quality
- Added fail-closed arbitrary screenshot policy (`ALLOW_ARBITRARY_PUBLIC_CAPTURE=false`, `EGRESS_PROXY_VERIFIED=false`) in `backend/config.py` and `backend/capture/capture_service.py`.
- Implemented commit-pinned source excerpt slicing, binary/generated filtering, secret redaction, and safe Python AST symbol extraction (`backend/intelligence/source_excerpts.py`).
- Added repository-type-adapted educational objectives, adaptive chapter selection, and grounded execution flow schemas (`backend/intelligence/learning_objectives.py`).
- Added deterministic storyboard quality evaluator (`backend/intelligence/quality_evaluator.py`) producing actionable `QualityIssue` items and `chapters_needing_revision`.
- Added incremental AST & screenshot knowledge graph enrichment (`backend/intelligence/graph_enrichment.py`).
- Fetched verified pinned `src/flask/app.py:108-125` (`class Flask`, commit `49943b5a9441`, `39` AST symbols) and generated Flask + Excalidraw Milestone 8 overview artifacts and `outputs/improved_chapter_demo.mp4`.
- Verified with `108` passing Python tests (`tests/test_milestone8.py` added) and `22` passing JavaScript tests.

### Milestone 9 — End-to-End Repository Video Orchestration
- Added persistent job schemas (`backend/models/video_job.py`) and SQLite tables (`video_generation_jobs`, `video_job_stages`) with atomic worker locking (`claim_video_job`), crash recovery (`mark_interrupted_jobs_paused`), and authoritative column sync.
- Built 11-stage resumable orchestration pipeline (`backend/orchestration/pipeline.py`), Node.js `CompositionBuilder` + HyperFrames bridge with cancellation (`render_bridge.py`), and lightweight SQLite-backed background worker (`worker.py`).
- Exposed REST job API (`backend/api/video_jobs.py`) and unified CLI (`python -m backend.cli generate-video --repo <url>`).
- Verified with `116` passing Python tests (`tests/test_video_orchestration.py` + `test_final_storytelling.py`) and `22` passing JavaScript tests.

### Milestone 10 — Frontend, Generation Dashboard & Video Learning Library
- Added viewer-facing narration citation sanitation (`strip_inline_evidence_markers`) and word-boundary truncation (`truncate_summary_safely`) in `backend/audio/narration_cleaner.py`, wired into `pipeline.py` and job detail/caption APIs.
- Extended `backend/api/video_jobs.py` with HTTP `206 Partial Content` byte-range streaming (`GET /video`), `GET /captions` (WebVTT), `GET /thumbnail`, and `GET /details` (redacting `output_dir`). Added CORS middleware in `backend/main.py`.
- Built React + TypeScript + Vite + Lucide frontend under `frontend/` (`HomePage`, `LibraryPage`, `JobProgressPage`, `WatchPage`) using the warm paper/teal/amber RepoSketch theme.
- Verified with `119` passing Python tests (`tests/test_milestone10.py` added), `23` passing JS tests (`frontend/tests/urlValidator.test.mjs` added), clean `vite build`, and live Playwright browser checks against the real 40.6 MB Flask video (`job_20261229_091305_48d73914`).

### Milestone 11 — On-Demand Component Deep Dives
- Extended `VideoGenerationRequest`, `VideoGenerationJob`, and `GenerationManifest` (`backend/models/video_job.py`) with `component_id`, `component_name`, `parent_job_id`, and `generation_fingerprint`.
- Created `backend/orchestration/component_context.py` for component membership validation, bounded 1-hop context retrieval, and deterministic cache fingerprinting (reusing compatible completed deep dives).
- Extended the existing 11-stage `VideoOrchestrationService` (`backend/orchestration/pipeline.py`) and CLI (`backend/cli.py`) to run `component_deep_dive` jobs: reusing cached repo/arch/graph artifacts, incrementally fetching component source files at the pinned commit SHA, enriching the `KnowledgeGraph` via Python AST, generating focused chapters, and highlighting the target component in `diagram_focus`.
- Added repository/component deep-dive endpoints (`GET /api/videos/repositories/{owner}/{repo}/components`, `/components/{id}/context`, `/videos`) and wired **Generate deep dive** / **Open deep dive** actions into the frontend `Architecture` tab (`WatchPage.tsx`) and `Overview` / `Deep dive` badges into `LibraryPage.tsx`.
- Verified with `122` passing Python tests (`tests/test_milestone11.py` added), `23` passing JS tests, and clean `tsc -b && vite build`.

Explicitly deferred:
- Whisper forced alignment (optional interface defined, not installed)
- Authentication, billing, cloud deployment, and complete multi-video course generation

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
