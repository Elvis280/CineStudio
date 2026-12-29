# Targeted Evidence Retrieval & Source Excerpts (`docs/evidence-retrieval.md`)

Implemented in `backend/intelligence/source_excerpts.py` and `backend/intelligence/graph_enrichment.py`.

## Design
- Fetches pinned source files at the repository's resolved commit SHA (`raw.githubusercontent.com` / `GitHubClient`) rather than cloning the whole repository.
- Rejects binary files (null bytes) and generated/vendored paths (`_pb2.py`, `.min.js`, `node_modules/`, `vendor/`, `dist/`, `build/`).
- Redacts potential hardcoded secrets (`API_KEY`, `ghp_*`, `sk-*`, `AIza*`, PEM private keys) before persisting or sending excerpts to an LLM.
- Parses Python AST safely (never executes repository code) to extract `class`, `function`, `method`, and `route` symbols with exact line ranges.
- Verifies every displayed snippet matches the retrieved pinned source lines via `verify_excerpt_matches_source()`.

## Incremental Graph Enrichment
- `enrich_graph_with_source_excerpt()` adds `FILE`, `CLASS`, `FUNCTION`, `ENDPOINT`, and `VISUAL_ASSET` (excerpt) nodes with `DIRECTLY_OBSERVED` provenance.
- `enrich_graph_with_screenshot()` attaches validated `ScreenshotArtifact` and normalized `ScreenshotRegion` nodes without inferring backend behavior from visible UI.
