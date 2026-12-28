# RepoSketch — Backend API (Milestones 1–3)

RepoSketch converts public GitHub repositories into narrated educational videos.

- **Milestone 1:** Repository ingestion, file filtering, deterministic technology detection, and SQLite persistence.
- **Milestone 2:** Verified GitDiagram integration (MCP + Markdown fallback), manual architecture import, contextual technology classification, and persistent NetworkX knowledge graph.
- **Milestone 3:** Evidence-grounded storytelling and validated storyboard JSON generation (`OVERVIEW` and `COMPONENT_DEEP_DIVE`).

> Actual video rendering, narration audio synthesis, mascot animation, Playwright capture, and frontend UI are deferred to later milestones.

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

## Testing

```powershell
pytest -v
```

## Example Artifacts

- [examples/storyboards/flask_overview_storyboard.json](examples/storyboards/flask_overview_storyboard.json) — sample `OVERVIEW` storyboard (mock LLM + live GitDiagram MCP)
- [examples/storyboards/flask_component_storyboard.json](examples/storyboards/flask_component_storyboard.json) — sample `COMPONENT_DEEP_DIVE` storyboard (`comp:flask_application`)

## Documentation

- [docs/storytelling-engine.md](docs/storytelling-engine.md)
- [docs/storyboard-schema.md](docs/storyboard-schema.md)
- [docs/evidence-and-grounding.md](docs/evidence-and-grounding.md)
- [docs/gitdiagram-integration.md](docs/gitdiagram-integration.md)
- [docs/knowledge-graph.md](docs/knowledge-graph.md)
- [docs/architecture.md](docs/architecture.md)
