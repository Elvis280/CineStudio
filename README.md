# RepoSketch

RepoSketch turns any public GitHub repository into a narrated, animated `1080p` educational video.

Give it a repo URL and it automatically indexes the code, fetches its architecture from GitDiagram, writes a plain-English script with Groq/Gemini, synthesizes narration with Edge TTS, and renders an animated explainer with a procedural stickman host using GSAP and HyperFrames.

Each overview video follows a simple 4-part flow:
1. **Intro & Purpose** — short hook explaining what the repo is and why it exists (with live word highlighting).
2. **Architecture Walkthrough** — GitDiagram overview, then zooms into each group with pop-in thought-bubble cards highlighting each component and its direct connections.
3. **Tech Stack** — core technologies used and why each was chosen.
4. **Closing** — quick recap and sign-off.

You can also open any component in the web UI to generate an on-demand **component deep dive** video. Closed captions are saved separately as `.srt` and `.vtt` files (not burned into the video).

## Setup

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Copy `.env.example` to `.env`. By default `LLM_PROVIDER=disabled` so no paid model is used implicitly:

```env
GITHUB_TOKEN=
DATABASE_PATH=data/reposketch.db
LLM_PROVIDER=disabled   # mock | openai_compatible | disabled
LLM_BASE_URL=
LLM_API_KEY=
LLM_MODEL=
LLM_TIMEOUT_SECONDS=60
MAX_CONTEXT_TOKENS=12000
MAX_SOURCE_FILES_PER_GENERATION=8
MAX_LLM_CALLS_PER_GENERATION=20
MAX_GENERATION_SECONDS=180
```

Run the server:

```powershell
uvicorn backend.main:app --reload
```

## API Endpoints

### Ingestion & Architecture (Milestones 1–2)
- `GET /health`
- `POST /api/repositories/index`
- `GET /api/repositories/{owner}/{repo}`
- `GET /api/repositories/{owner}/{repo}/technologies`
- `POST /api/repositories/{owner}/{repo}/architecture`
- `GET /api/repositories/{owner}/{repo}/architecture`
- `POST /api/repositories/{owner}/{repo}/architecture/import`
- `POST /api/repositories/{owner}/{repo}/graph`
- `GET /api/repositories/{owner}/{repo}/graph`
- `GET /api/repositories/{owner}/{repo}/components`
- `GET /api/repositories/{owner}/{repo}/components/{component_id}`
- `GET /api/repositories/{owner}/{repo}/components/{component_id}/graph`

### Storyboards (Milestones 3 & 3.1)
- `POST /api/repositories/{owner}/{repo}/storyboards` — `{"mode": "OVERVIEW" | "COMPONENT_DEEP_DIVE", "component_id": "...", "force_refresh": false}` (runs synchronously within configured budgets)
- `POST /api/storyboards/{storyboard_id}/resume` — resume an interrupted or partial generation from SQLite checkpoints
- `GET /api/repositories/{owner}/{repo}/storyboards` — list persisted generation summaries
- `GET /api/storyboards/{storyboard_id}` — retrieve full persisted `GenerationRecord` (includes `provider_availability`, `task_routing`, `providers_used`, `token_usage`, `fallback_history`, and `resumed_from_checkpoint`)

### Audio & Timeline Synchronization (Milestone 5)
- `POST /api/storyboards/{storyboard_id}/audio` — synthesize per-scene narration with Edge TTS, cache artifacts, and compile the adaptive `VideoTimeline` (`retry_failed_only` supported)
- `GET /api/storyboards/{storyboard_id}/audio` — inspect audio synthesis status and per-scene artifact metadata
- `GET /api/storyboards/{storyboard_id}/timeline` — retrieve the compiled `VideoTimeline` (offsets, cues, subtitles, mouth events)
- `GET /api/storyboards/{storyboard_id}/scenes/{scene_id}/timing` — retrieve timing and sync metadata for one scene

### Application Discovery & Screenshot Capture (Milestone 7)
- `POST /api/repositories/{owner}/{repo}/applications/discover` — discover, classify, and rank candidate URLs from repository metadata, README, and user inputs
- `POST /api/repositories/{owner}/{repo}/screenshots/capture` — capture validated public URLs via isolated Playwright Chromium with freshness caching
- `GET /api/repositories/{owner}/{repo}/screenshots` — list persisted screenshot artifacts
- `GET /api/repositories/{owner}/{repo}/screenshots/{artifact_id}` — inspect one artifact and its normalized region coordinates
- `POST /api/repositories/{owner}/{repo}/screenshots/{artifact_id}/refresh` — bypass cache and re-capture a single artifact

### End-to-End Video Generation CLI & API (Milestone 9)
```powershell
python -m backend.cli generate-video --repo https://github.com/pallets/flask
```
- `POST /api/videos/jobs` · `GET /api/videos/jobs` · `GET /api/videos/jobs/{job_id}` · `GET /api/videos/jobs/{job_id}/progress`
- `POST /api/videos/jobs/{job_id}/cancel` · `POST /api/videos/jobs/{job_id}/resume` · `GET /api/videos/jobs/{job_id}/artifacts` · `GET /api/videos/jobs/{job_id}/video`

## Testing

```powershell
# Backend Python tests (130 tests)
pytest -q

# Renderer & frontend JavaScript tests (31 tests)
node --test renderer/tests/characterEngine.test.mjs renderer/tests/vectorMascot.test.mjs renderer/tests/visualEngine.test.mjs renderer/tests/stickmanEngine.test.mjs renderer/tests/visualQuality.test.mjs renderer/tests/shotRenderer.test.mjs frontend/tests/urlValidator.test.mjs
```

See [docs/character-engine.md](docs/character-engine.md), [docs/audio-engine.md](docs/audio-engine.md), and [docs/timeline-synchronization.md](docs/timeline-synchronization.md).

## Example Artifacts

- [examples/storyboards/flask_overview_storyboard.json](examples/storyboards/flask_overview_storyboard.json) — sample `OVERVIEW` storyboard (mock LLM + live GitDiagram MCP)
- [examples/storyboards/flask_component_storyboard.json](examples/storyboards/flask_component_storyboard.json) — sample `COMPONENT_DEEP_DIVE` storyboard (`comp:flask_application`)

## Documentation

- [docs/component-deep-dives.md](docs/component-deep-dives.md)
- [docs/frontend.md](docs/frontend.md)
- [docs/local-development.md](docs/local-development.md)
- [docs/video-orchestration.md](docs/video-orchestration.md)
- [docs/generation-jobs.md](docs/generation-jobs.md)
- [docs/checkpoint-recovery.md](docs/checkpoint-recovery.md)
- [docs/evidence-retrieval.md](docs/evidence-retrieval.md)
- [docs/educational-quality.md](docs/educational-quality.md)
- [docs/application-discovery.md](docs/application-discovery.md)
- [docs/screenshot-capture.md](docs/screenshot-capture.md)
- [docs/browser-security.md](docs/browser-security.md)
- [docs/stickman-engine.md](docs/stickman-engine.md)
- [docs/visual-engine.md](docs/visual-engine.md)
- [docs/scene-templates.md](docs/scene-templates.md)
- [docs/diagram-rendering.md](docs/diagram-rendering.md)
- [docs/asset-registry.md](docs/asset-registry.md)
- [docs/audio-engine.md](docs/audio-engine.md)
- [docs/timeline-synchronization.md](docs/timeline-synchronization.md)
- [docs/storytelling-engine.md](docs/storytelling-engine.md)
- [docs/storyboard-schema.md](docs/storyboard-schema.md)
- [docs/evidence-and-grounding.md](docs/evidence-and-grounding.md)
- [docs/gitdiagram-integration.md](docs/gitdiagram-integration.md)
- [docs/knowledge-graph.md](docs/knowledge-graph.md)
- [docs/architecture.md](docs/architecture.md)
