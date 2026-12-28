"""End-to-end API tests for Milestone 2 architecture and knowledge graph endpoints."""

from __future__ import annotations

import base64
import json
from pathlib import Path

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

from backend.config import Settings
from backend.main import create_app


def _mock_github() -> httpx.MockTransport:
    pyproject_b64 = base64.b64encode(
        b'[project]\nname = "flask"\nrequires-python = ">=3.11"\ndependencies = ["flask>=3.0"]\n'
    ).decode("ascii")
    app_b64 = base64.b64encode(b"from flask import Flask\napp = Flask(__name__)\n").decode("ascii")

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/repos/pallets/flask":
            return httpx.Response(200, json={"default_branch": "main", "language": "Python"})
        if path == "/repos/pallets/flask/commits/main":
            return httpx.Response(200, json={"sha": "sha-api-1"})
        if path == "/repos/pallets/flask/languages":
            return httpx.Response(200, json={"Python": 10000})
        if path == "/repos/pallets/flask/readme":
            return httpx.Response(404)
        if path == "/repos/pallets/flask/git/trees/sha-api-1":
            return httpx.Response(
                200,
                json={
                    "truncated": False,
                    "tree": [
                        {"path": "pyproject.toml", "type": "blob", "size": 90, "sha": "p1"},
                        {"path": "src/flask/app.py", "type": "blob", "size": 45, "sha": "a1"},
                    ],
                },
            )
        if path == "/repos/pallets/flask/contents/pyproject.toml":
            return httpx.Response(200, json={"encoding": "base64", "content": pyproject_b64, "size": 90})
        if path == "/repos/pallets/flask/contents/src/flask/app.py":
            return httpx.Response(200, json={"encoding": "base64", "content": app_b64, "size": 45})
        return httpx.Response(404)

    return httpx.MockTransport(handler)


def _mock_gitdiagram() -> httpx.MockTransport:
    md = """# Architecture of pallets/flask (GitDiagram)
## Explanation
Micro framework core.
## Components (1)
### Core
- **Flask Core** (`src/flask/app.py`): Main app class.
## Mermaid diagram
```mermaid
flowchart TD
  core["Flask Core"]
```
"""

    def handler(request: httpx.Request) -> httpx.Response:
        sse = "data: " + json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "result": {
                    "_meta": {
                        "com.gitdiagram/diagram": {
                            "status": "found",
                            "repository": "pallets/flask",
                            "diagramUrl": "https://gitdiagram.com/pallets/flask",
                        }
                    },
                    "content": [{"type": "text", "text": md}],
                },
            }
        )
        return httpx.Response(200, text=sse)

    return httpx.MockTransport(handler)


@pytest.mark.asyncio
async def test_architecture_and_graph_api_endpoints(tmp_path: Path) -> None:
    settings = Settings(
        github_token=None,
        database_path=tmp_path / "m2_api.db",
        max_index_files=1000,
        max_file_size_bytes=262_144,
        max_total_download_bytes=1_048_576,
    )
    app = create_app(
        settings=settings,
        github_transport=_mock_github(),
        gitdiagram_transport=_mock_gitdiagram(),
    )
    app.state.database.initialize()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Graph before indexing returns 404
        pre_graph = await client.post("/api/repositories/pallets/flask/graph")
        assert pre_graph.status_code == 404

        # 1. Index repository
        idx = await client.post("/api/repositories/index", json={"url": "https://github.com/pallets/flask"})
        assert idx.status_code == 200

        # 2. Fetch architecture from GitDiagram MCP
        arch_post = await client.post("/api/repositories/pallets/flask/architecture")
        assert arch_post.status_code == 200
        arch = arch_post.json()
        assert arch["provider_status"] == "available"
        assert arch["version_status"] == "unknown"

        arch_get = await client.get("/api/repositories/pallets/flask/architecture")
        assert arch_get.status_code == 200
        assert arch_get.json()["from_cache"] is True

        # 3. Build & paginate knowledge graph
        g_post = await client.post("/api/repositories/pallets/flask/graph?offset=0&limit=50")
        assert g_post.status_code == 200
        g_data = g_post.json()
        assert g_data["coverage"]["architecture_available"] is True
        assert g_data["coverage"]["components_included"] == 1

        g_get = await client.get("/api/repositories/pallets/flask/graph?offset=0&limit=50")
        assert g_get.status_code == 200
        assert g_get.json()["total_nodes"] == g_data["total_nodes"]

        # 4. Components & subgraph
        comps = await client.get("/api/repositories/pallets/flask/components")
        assert comps.status_code == 200
        assert len(comps.json()) == 1
        comp_id = comps.json()[0]["id"]

        detail = await client.get(f"/api/repositories/pallets/flask/components/{comp_id}")
        assert detail.status_code == 200
        assert "src/flask/app.py" in detail.json()["source_files"]

        sub = await client.get(f"/api/repositories/pallets/flask/components/{comp_id}/graph?depth=2")
        assert sub.status_code == 200
        assert any(n["id"] == comp_id for n in sub.json()["nodes"])

        # 5. Manual import replaces active artifact with verified commit
        imp = await client.post(
            "/api/repositories/pallets/flask/architecture/import",
            json={
                "mermaid_source": 'flowchart TD\n  web["Web Entry [src/flask/app.py]"]',
                "provider_commit_sha": "sha-api-1",
            },
        )
        assert imp.status_code == 200
        assert imp.json()["provider_status"] == "manual_import"
        assert imp.json()["version_status"] == "verified_match"
