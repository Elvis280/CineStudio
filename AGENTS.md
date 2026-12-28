# RepoSketch — Engineering Guide (`AGENTS.md`)

## Product Vision & Scope

RepoSketch converts public GitHub repositories into narrated educational videos using a recurring professional doodle mascot.

- The default overview video explains the project's purpose, technology stack, major features, GitDiagram architecture, and primary user/execution flows using real application screenshots when available.
- A persistent knowledge graph enables on-demand component-specific videos.
- Complete course generation is deferred. Video duration is adaptive.
- Planned future integrations: GitDiagram, NetworkX, SQLite, HyperFrames, GSAP, Edge TTS, optional Whisper, Playwright, and FFmpeg.

## Current Milestone: Milestone 1 — Repository Ingestion

Implemented scope:
- Strict public GitHub URL validation and normalization (`backend/ingestion/url_parser.py`).
- Asynchronous GitHub REST API client (`backend/ingestion/github_client.py`) with optional `GITHUB_TOKEN`, timeouts, bounded retries, rate-limit handling, and bounded subtree traversal for truncated trees.
- File filtering, classification, and download budget enforcement (`backend/ingestion/file_filter.py`).
- Deterministic, parser-based technology detection (`backend/analysis/technology_detector.py`) covering `package.json`, `requirements*.txt`, `pyproject.toml`, `Dockerfile`, `docker-compose.yml`, `Cargo.toml`, `go.mod`, and `pom.xml`, plus GitHub language stats and import-based confirmation on bounded entrypoint files.
- Typed Pydantic v2 schemas (`backend/models/repository.py`).
- Idempotent SQLite persistence using Python's `sqlite3` standard library (`backend/storage/database.py`), versioned by `(owner, repo, commit_sha)`.
- FastAPI service (`backend/main.py`, `backend/api/repositories.py`) with `/health`, `POST /api/repositories/index`, `GET /api/repositories/{owner}/{repo}`, and `GET /api/repositories/{owner}/{repo}/technologies`.

Explicitly deferred (do NOT add in Milestone 1):
- LLM integration
- Video generation / HyperFrames / TTS / FFmpeg orchestration
- Frontend UI

## Engineering Constraints

1. **Never fetch arbitrary user-supplied URLs.** All HTTP requests go through `GitHubClient` against `github_api_base_url` using validated `owner`/`repo` values.
2. **Pin repository reads to the resolved commit SHA.** All tree, README, and file content fetches pass the commit SHA resolved from the default branch.
3. **Never execute untrusted repository code** or install dependencies from target repositories.
4. **Enforce bounded resource limits.** Respect `MAX_INDEX_FILES`, `MAX_FILE_SIZE_BYTES`, `MAX_TOTAL_DOWNLOAD_BYTES`, subtree traversal caps, and manifest/source probe caps. Report partial indexing explicitly in `status` and `limitations`.
5. **Deterministic evidence over guesses.** Use proper parsers (`json`, `tomllib`, `pyyaml`, `xml.etree.ElementTree`, Python `ast`) and distinguish `declared_dependency` from `confirmed_usage`, `configured_infrastructure`, and `detected_language`. Do not fabricate project-specific responsibilities.
6. **Parameterized SQL only.** Never interpolate repository values into SQL strings.
7. **Always close SQLite connections cleanly** (via context manager) to avoid Windows file locking issues.
8. **Never commit secrets or `.env` files.**
9. **Leave `renderer/` untouched** during backend milestones unless explicitly requested.

## Architecture Overview

```text
FastAPI (backend/main.py, backend/api/repositories.py)
  └── RepositoryService (backend/services/repository_service.py)
        ├── parse_github_url (backend/ingestion/url_parser.py)
        ├── RepositoryDatabase (backend/storage/database.py)  [SQLite commit-SHA cache]
        ├── GitHubClient (backend/ingestion/github_client.py) [async HTTPX]
        └── RepositoryIndexer (backend/ingestion/repository_indexer.py)
              ├── file_filter (backend/ingestion/file_filter.py)
              └── TechnologyDetector (backend/analysis/technology_detector.py)
```
