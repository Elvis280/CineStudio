"""End-to-end API tests for Milestone 3 storyboard generation and persistence."""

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
            return httpx.Response(
                200,
                json={
                    "description": "The Python micro framework for building web applications.",
                    "default_branch": "main",
                    "homepage": "https://flask.palletsprojects.com",
                    "language": "Python",
                },
            )
        if path == "/repos/pallets/flask/commits/main":
            return httpx.Response(200, json={"sha": "sha-sb-1"})
        if path == "/repos/pallets/flask/languages":
            return httpx.Response(200, json={"Python": 10000})
        if path == "/repos/pallets/flask/readme":
            return httpx.Response(404)
        if path == "/repos/pallets/flask/git/trees/sha-sb-1":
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
- **Flask Application** (`src/flask/app.py`): Main app class.
## Mermaid diagram
```mermaid
flowchart TD
  core["Flask Application"]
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
async def test_overview_component_cache_and_budget_endpoints(tmp_path: Path) -> None:
    settings = Settings(
        github_token=None,
        database_path=tmp_path / "m3_api.db",
        max_index_files=1000,
        max_file_size_bytes=262_144,
        max_total_download_bytes=1_048_576,
        llm_provider="mock",
    )
    app = create_app(
        settings=settings,
        github_transport=_mock_github(),
        gitdiagram_transport=_mock_gitdiagram(),
    )
    app.state.database.initialize()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Missing repository -> 404
        missing = await client.post(
            "/api/repositories/pallets/flask/storyboards",
            json={"mode": "OVERVIEW"},
        )
        assert missing.status_code == 404

        await client.post("/api/repositories/index", json={"url": "https://github.com/pallets/flask"})
        await client.post("/api/repositories/pallets/flask/architecture")
        await client.post("/api/repositories/pallets/flask/graph")

        # 1. Generate OVERVIEW storyboard
        ov_resp = await client.post(
            "/api/repositories/pallets/flask/storyboards",
            json={"mode": "OVERVIEW"},
        )
        assert ov_resp.status_code == 200
        ov = ov_resp.json()
        assert ov["status"] == "complete"
        assert ov["is_mock"] is True
        assert ov["repository_classification"]["category"] == "library_or_framework"
        assert ov["repository_classification"]["has_deployed_app_evidence"] is False
        assert ov["validation_report"]["is_valid"] is True
        assert ov["storyboard"]["total_duration_seconds"] is None
        assert ov["from_cache"] is False
        sb_id = ov["storyboard_id"]

        # 2. Second identical call reuses SQLite cache
        ov_cached = await client.post(
            "/api/repositories/pallets/flask/storyboards",
            json={"mode": "OVERVIEW"},
        )
        assert ov_cached.status_code == 200
        assert ov_cached.json()["from_cache"] is True
        assert ov_cached.json()["storyboard_id"] == sb_id

        # 3. Missing component_id for COMPONENT_DEEP_DIVE -> 400
        bad_comp = await client.post(
            "/api/repositories/pallets/flask/storyboards",
            json={"mode": "COMPONENT_DEEP_DIVE"},
        )
        assert bad_comp.status_code == 400

        # 4. Generate COMPONENT_DEEP_DIVE storyboard
        comps = (await client.get("/api/repositories/pallets/flask/components")).json()
        comp_id = comps[0]["id"]
        comp_resp = await client.post(
            "/api/repositories/pallets/flask/storyboards",
            json={"mode": "COMPONENT_DEEP_DIVE", "component_id": comp_id},
        )
        assert comp_resp.status_code == 200
        comp_sb = comp_resp.json()
        assert comp_sb["mode"] == "COMPONENT_DEEP_DIVE"
        assert comp_sb["selected_component_id"] == comp_id
        assert comp_sb["validation_report"]["is_valid"] is True

        # 5. List & retrieve storyboards
        summaries = (await client.get("/api/repositories/pallets/flask/storyboards")).json()
        assert len(summaries) == 2

        fetched = await client.get(f"/api/storyboards/{sb_id}")
        assert fetched.status_code == 200
        assert fetched.json()["storyboard_id"] == sb_id


@pytest.mark.asyncio
async def test_unconfigured_llm_returns_503_and_budget_marks_partial(tmp_path: Path) -> None:
    unconf_settings = Settings(
        github_token=None,
        database_path=tmp_path / "m3_unconf.db",
        max_index_files=1000,
        max_file_size_bytes=262_144,
        max_total_download_bytes=1_048_576,
        llm_provider="disabled",
    )
    app = create_app(
        settings=unconf_settings,
        github_transport=_mock_github(),
        gitdiagram_transport=_mock_gitdiagram(),
    )
    app.state.database.initialize()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        await client.post("/api/repositories/index", json={"url": "https://github.com/pallets/flask"})
        await client.post("/api/repositories/pallets/flask/graph")
        resp = await client.post(
            "/api/repositories/pallets/flask/storyboards",
            json={"mode": "OVERVIEW"},
        )
        assert resp.status_code == 503

    # Budget cap marks partial
    budget_settings = Settings(
        github_token=None,
        database_path=tmp_path / "m3_budget.db",
        max_index_files=1000,
        max_file_size_bytes=262_144,
        max_total_download_bytes=1_048_576,
        llm_provider="mock",
        max_llm_calls_per_generation=2,
    )
    app2 = create_app(
        settings=budget_settings,
        github_transport=_mock_github(),
        gitdiagram_transport=_mock_gitdiagram(),
    )
    app2.state.database.initialize()

    async with AsyncClient(transport=ASGITransport(app=app2), base_url="http://test") as client:
        await client.post("/api/repositories/index", json={"url": "https://github.com/pallets/flask"})
        await client.post("/api/repositories/pallets/flask/graph")
        resp = await client.post(
            "/api/repositories/pallets/flask/storyboards",
            json={"mode": "OVERVIEW"},
        )
        assert resp.status_code == 200
        assert resp.json()["status"] == "partial"
        assert resp.json()["llm_calls_used"] <= 2
