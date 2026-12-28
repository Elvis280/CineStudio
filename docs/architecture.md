# RepoSketch Backend Architecture (Milestone 2)

```text
FastAPI (backend/main.py)
├── backend/api/repositories.py
│     └── RepositoryService (backend/services/repository_service.py)
│           ├── url_parser.py
│           ├── GitHubClient (async HTTPX, commit-SHA pinned)
│           ├── RepositoryIndexer (file_filter + TechnologyDetector with context)
│           └── RepositoryDatabase (SQLite)
│
└── backend/api/architecture.py
      ├── ArchitectureService (backend/architecture/architecture_service.py)
      │     ├── ArchitectureProvider (ABC)
      │     ├── GitDiagramClient (verified MCP + Markdown fallback, no GitHub token)
      │     ├── manual_provider.py (Mermaid/metadata import + sanitization)
      │     └── markdown_parser.py (untrusted input sanitizer + parser)
      │
      └── KnowledgeGraphBuilder / queries / serializer / validator (backend/graph/)
            ├── NetworkX MultiDiGraph
            └── RepositoryDatabase (SQLite: artifacts, graphs, nodes, edges)
```

## Non-Destructive SQLite Migrations

`RepositoryDatabase.initialize()` creates new tables with `CREATE TABLE IF NOT EXISTS` and inspects existing table columns via `PRAGMA table_info(technologies)` to add `context TEXT NOT NULL DEFAULT 'core_runtime'` without dropping or altering existing Milestone 1 rows.

## Provenance & Security Rules

1. `GITHUB_TOKEN` is only ever sent to `github_api_base_url` — never to GitDiagram.
2. Repository commits and architecture provider artifacts are versioned separately.
3. Previously `verified_match` artifacts are not silently overwritten by unverified artifacts.
4. All Mermaid source and provider responses are treated as untrusted input; `<script>` blocks and `click` directives are stripped before storage.
5. All SQL queries are parameterized and connections are closed cleanly on every operation.
