# RepoSketch — Repository Ingestion Backend (Milestone 1)

RepoSketch converts public GitHub repositories into narrated educational videos. **Milestone 1** implements the repository ingestion, file indexing, deterministic technology detection, and SQLite persistence backend using FastAPI.

> Video generation, frontend UI, and LLM integration are intentionally deferred to later milestones.

## Features

- **Strict GitHub URL validation & normalization** (`https://github.com/<owner>/<repo>`, trailing slashes, `.git` suffixes; rejects unsupported hosts, credentials, query strings, and non-repo paths).
- **Async GitHub REST API client** (`httpx`) pinned to the resolved commit SHA with optional `GITHUB_TOKEN`, request timeouts, bounded retries, rate-limit handling, and bounded subtree traversal for truncated trees.
- **File filtering & download budgets** excluding `node_modules`, `.git`, virtualenvs, build/dist artifacts, lockfiles, binaries, minified assets, and datasets/model weights while retaining manifests, configs, READMEs, entrypoints, and source metadata.
- **Deterministic technology detection** without LLM calls using `json`, `tomllib`, `PyYAML`, `xml.etree.ElementTree`, and Python `ast` across `package.json`, `requirements*.txt`, `pyproject.toml`, `Dockerfile`, `docker-compose.yml`, `Cargo.toml`, `go.mod`, and `pom.xml`. Distinguishes declared dependencies from confirmed usage and configured infrastructure.
- **Idempotent SQLite storage** keyed by repository identity and commit SHA so unchanged repositories reuse cached profiles.
- **FastAPI REST API** with clean HTTP status codes (`400`, `404`, `429`, `502`).

## Setup

### 1. Create/activate virtual environment and install dependencies

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. Configure environment variables

Copy `.env.example` to `.env` and optionally set `GITHUB_TOKEN` to raise GitHub API rate limits:

```env
GITHUB_TOKEN=
DATABASE_PATH=data/reposketch.db
MAX_INDEX_FILES=50000
MAX_FILE_SIZE_BYTES=262144
MAX_TOTAL_DOWNLOAD_BYTES=10485760
```

These limits are configurable safeguards, not guarantees of complete indexing for very large repositories.

### 3. Run the server

```powershell
uvicorn backend.main:app --reload
```

Interactive OpenAPI docs are available at `http://127.0.0.1:8000/docs`.

## API Usage

### Health check

```bash
curl http://127.0.0.1:8000/health
```

### Index a repository

```bash
curl -X POST http://127.0.0.1:8000/api/repositories/index \
  -H "Content-Type: application/json" \
  -d '{"url": "https://github.com/pallets/flask"}'
```

Pass `"force_refresh": true` to bypass the commit-SHA cache.

### Retrieve cached repository profile

```bash
curl http://127.0.0.1:8000/api/repositories/pallets/flask
```

### Retrieve detected technologies

```bash
curl http://127.0.0.1:8000/api/repositories/pallets/flask/technologies
```

### Error status codes

| Status | Meaning |
| --- | --- |
| `400` | Invalid or unsupported GitHub repository URL |
| `404` | Repository not found on GitHub or not yet indexed |
| `429` | GitHub API rate limit exceeded |
| `502` | Upstream GitHub API failure or timeout |

## Testing

Run the automated test suite (mocked HTTPX transport, no network required):

```powershell
pytest -v
```

## Known Limitations

- Unauthenticated GitHub API requests are limited to 60 requests/hour per IP. Set `GITHUB_TOKEN` for larger or frequent indexing.
- Very large repositories whose recursive Git tree is truncated fall back to bounded BFS subtree traversal (`max_subtree_requests=50` by default) and return `status="partial"` with explicit `limitations`.
- Import-based confirmation (`confirmed_usage`) inspects only a bounded set of entrypoint source files (`max_source_probes=15` by default), so dependencies imported solely in deeper modules remain classified as `declared_dependency`.
- Deployment URL candidate extraction is heuristic and checks the GitHub homepage field plus hint-matched lines in the README.
- Sub-package manifests in monorepos (e.g. `examples/*`) are indexed alongside root manifests up to `max_manifest_downloads=40`.
