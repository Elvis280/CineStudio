# Persistent Repository Knowledge Graph

RepoSketch builds a deterministic, provenance-tracked **NetworkX `MultiDiGraph`** for each indexed repository commit and persists it in SQLite.

## Node Types

Active in Milestone 2:
- `repository` — canonical root node (`repo:<owner>/<repo>`)
- `directory` — indexed directory paths (`dir:<path>`)
- `file` — included repository files (`file:<path>`)
- `technology` — detected languages, frameworks, databases, runtimes, build tools (`tech:<category>:<name>`)
- `component` — architecture components from GitDiagram or manual import (`comp:<slug>`)
- `external_service` — supported in schema

Reserved for future milestones:
- `function`, `class`, `endpoint`, `user_flow`, `visual_asset`

## Edge Types

- `contains` — repository → directory/file/component, directory → subdirectory/file
- `implements` — validated file/directory → architecture component
- `depends_on` — reserved dependency edge
- `communicates_with` — architecture component → architecture component
- `declares_dependency` — repository → declared/detected technology
- `uses_technology` — repository → confirmed-usage technology
- `configured_with` — repository → infrastructure/runtime technology
- `references` — manifest/config file → technology

## Evidence Classification vs. Analysis Coverage

Every node and edge carries an explicit `evidence_classification`:
- `directly_observed` — GitHub metadata, tree entries, confirmed imports
- `declared` — manifest declarations, language stats, config files
- `provider_inferred` — GitDiagram components, connections, and validated references
- `user_imported` — manually imported Mermaid/structured architecture
- `unresolved` — reserved for unresolved references

Unverified source references from GitDiagram are **never** converted into `implements` edges; they are recorded in `unverified_source_paths` on the component node and counted in `AnalysisCoverage.unverified_source_references`.

Separately, `AnalysisCoverage` tracks:
- `repository_indexing_status`, `tree_truncated`
- `architecture_available`, `architecture_provider`, `architecture_provider_status`, `architecture_version_status`
- Node/component/technology/reference counts
- `graph_truncated`, `max_nodes_limit`, `max_edges_limit`

## Graphs Without GitDiagram

When no architecture artifact is available, the builder still creates a valid graph from repository structure, files, and detected technologies. No architecture components are invented, and a limitation message is recorded.

## Bounds & Queries

- `MAX_GRAPH_NODES` (default `5000`) and `MAX_GRAPH_EDGES` (default `15000`) cap graph size and mark `coverage.graph_truncated = true` when exceeded.
- API pagination (`offset`, `limit`) bounds graph responses.
- Component subgraph queries (`depth`, `max_nodes`) bound traversal and avoid expanding indiscriminately through the root repository node.
