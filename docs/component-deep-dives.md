# On-Demand Component Deep Dives (`docs/component-deep-dives.md`)

Implemented in Milestone 11 by extending the existing 11-stage `VideoOrchestrationService` — zero separate pipeline required.

## CLI Usage
```powershell
python -m backend.cli generate-video `
  --repo https://github.com/pallets/flask `
  --video-type component_deep_dive `
  --component-id comp:request_context `
  --parent-job-id job_20261229_091305_48d73914
```

## API Endpoints
- `GET /api/videos/repositories/{owner}/{repo}/components` — lists architecture components and any existing deep-dive jobs for each.
- `GET /api/videos/repositories/{owner}/{repo}/components/{component_id}/context` — returns bounded 1-hop context subgraph, validated source paths, neighboring components, and provenance (`404` for invalid IDs).
- `GET /api/videos/repositories/{owner}/{repo}/videos` — returns `{ overviews, deep_dives }` grouped under the same repository.
- `POST /api/videos/jobs` — accepts `video_type: "component_deep_dive"`, `component_id`, optional `commit_sha`, and optional `parent_job_id`. Validates component membership before enqueuing and reuses compatible completed jobs by deterministic SHA-256 fingerprint unless `force_refresh: true`.

## Incremental Evidence & Graph Enrichment
For deep dives, Stage 3 (`evidence_retrieval`) builds a bounded 1-hop `ComponentContext` via `backend/orchestration/component_context.py`, fetches only the selected component's pinned source files (reusing `data/source_cache/`), extracts Python AST symbols safely, and persists new `DIRECTLY_OBSERVED` symbol/excerpt nodes into the existing `KnowledgeGraph` in SQLite.

## Frontend Workflow
Inside any video's **Architecture** tab (`WatchPage.tsx`), selecting a component reveals:
- **Generate deep dive** (when none exists)
- **Open deep dive** (when a completed deep dive exists)
- Live job status link (when queued/running/failed)

The **Library** page tags each card as `Overview` or `Deep dive: <component name>`.
