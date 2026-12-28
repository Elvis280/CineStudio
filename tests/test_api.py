"""Tests for FastAPI endpoints including caching and error status codes."""

from __future__ import annotations

import base64
from pathlib import Path

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

from backend.config import Settings
from backend.main import create_app


def _make_mock_github_transport(state: dict):
    readme_b64 = base64.b64encode(b"# Flask Demo\nLive: https://demo.example.com\n").decode("ascii")
    pyproject_b64 = base64.b64encode(
        b'[project]\nname = "flask-demo"\nrequires-python = ">=3.11"\ndependencies = ["flask>=3.0"]\n'
    ).decode("ascii")
    app_py_b64 = base64.b64encode(b"from flask import Flask\napp = Flask(__name__)\n").decode("ascii")

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/repos/pallets/missing":
            return httpx.Response(404, json={"message": "Not Found"})
        if path == "/repos/pallets/ratelimited":
            return httpx.Response(
                403,
                headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1999999999"},
                json={"message": "API rate limit exceeded"},
            )
        if path == "/repos/pallets/flask":
            return httpx.Response(
                200,
                json={
                    "description": "The Python micro framework",
                    "default_branch": "main",
                    "homepage": "https://flask.palletsprojects.com",
                    "language": "Python",
                    "license": {"spdx_id": "BSD-3-Clause"},
                    "stargazers_count": 68000,
                },
            )
        if path == "/repos/pallets/flask/commits/main":
            return httpx.Response(200, json={"sha": state["sha"]})
        if path == "/repos/pallets/flask/languages":
            state["tree_or_meta_fetches"] += 1
            return httpx.Response(200, json={"Python": 50000})
        if path == "/repos/pallets/flask/readme":
            return httpx.Response(
                200,
                json={"path": "README.md", "encoding": "base64", "content": readme_b64, "size": 45},
            )
        if path == "/repos/pallets/flask/git/trees/" + state["sha"]:
            return httpx.Response(
                200,
                json={
                    "truncated": False,
                    "tree": [
                        {"path": "README.md", "type": "blob", "size": 45, "sha": "r1"},
                        {"path": "pyproject.toml", "type": "blob", "size": 90, "sha": "p1"},
                        {"path": "app.py", "type": "blob", "size": 42, "sha": "a1"},
                        {"path": "node_modules/pkg/index.js", "type": "blob", "size": 10, "sha": "n1"},
                    ],
                },
            )
        if path == "/repos/pallets/flask/contents/pyproject.toml":
            return httpx.Response(
                200,
                json={"encoding": "base64", "content": pyproject_b64, "size": 90},
            )
        if path == "/repos/pallets/flask/contents/app.py":
            return httpx.Response(
                200,
                json={"encoding": "base64", "content": app_py_b64, "size": 42},
            )
        return httpx.Response(404)

    return httpx.MockTransport(handler)


@pytest.mark.asyncio
async def test_health_index_cache_and_get_endpoints(tmp_path: Path) -> None:
    state = {"sha": "commit-sha-1", "tree_or_meta_fetches": 0}
    settings = Settings(
        github_token=None,
        database_path=tmp_path / "api.db",
        max_index_files=1000,
        max_file_size_bytes=262_144,
        max_total_download_bytes=1_048_576,
    )
    app = create_app(settings=settings, github_transport=_make_mock_github_transport(state))
    app.state.database.initialize()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        health = await client.get("/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"

        # First index hits GitHub and stores profile
        first = await client.post(
            "/api/repositories/index",
            json={"url": "https://github.com/pallets/flask.git/"},
        )
        assert first.status_code == 200
        data = first.json()
        assert data["identity"]["owner"] == "pallets"
        assert data["identity"]["repo"] == "flask"
        assert data["commit_sha"] == "commit-sha-1"
        assert data["from_cache"] is False
        assert data["files_excluded"] == 1
        assert state["tree_or_meta_fetches"] == 1

        # Second index for unchanged commit reuses SQLite cache
        second = await client.post(
            "/api/repositories/index",
            json={"url": "https://github.com/pallets/flask"},
        )
        assert second.status_code == 200
        assert second.json()["from_cache"] is True
        assert state["tree_or_meta_fetches"] == 1

        # GET profile & technologies
        profile_resp = await client.get("/api/repositories/pallets/flask")
        assert profile_resp.status_code == 200
        assert profile_resp.json()["commit_sha"] == "commit-sha-1"

        tech_resp = await client.get("/api/repositories/pallets/flask/technologies")
        assert tech_resp.status_code == 200
        tech_names = {t["name"] for t in tech_resp.json()}
        assert "Flask" in tech_names
        assert "Python" in tech_names

        flask_tech = next(t for t in tech_resp.json() if t["name"] == "Flask")
        assert flask_tech["evidence_classification"] == "confirmed_usage"


@pytest.mark.asyncio
async def test_api_error_status_codes(tmp_path: Path) -> None:
    state = {"sha": "commit-sha-1", "tree_or_meta_fetches": 0}
    settings = Settings(
        github_token=None,
        database_path=tmp_path / "api_errors.db",
        max_index_files=1000,
        max_file_size_bytes=262_144,
        max_total_download_bytes=1_048_576,
    )
    app = create_app(settings=settings, github_transport=_make_mock_github_transport(state))
    app.state.database.initialize()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        bad_url = await client.post(
            "/api/repositories/index",
            json={"url": "https://evil.example.com/pallets/flask"},
        )
        assert bad_url.status_code == 400

        not_found = await client.post(
            "/api/repositories/index",
            json={"url": "https://github.com/pallets/missing"},
        )
        assert not_found.status_code == 404

        rate_limited = await client.post(
            "/api/repositories/index",
            json={"url": "https://github.com/pallets/ratelimited"},
        )
        assert rate_limited.status_code == 429

        missing_cached = await client.get("/api/repositories/nobody/nothing")
        assert missing_cached.status_code == 404

        missing_tech = await client.get("/api/repositories/nobody/nothing/technologies")
        assert missing_tech.status_code == 404
