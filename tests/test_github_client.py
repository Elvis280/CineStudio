"""Tests for GitHubClient using mocked HTTPX transport."""

from __future__ import annotations

import base64
from pathlib import Path

import httpx
import pytest

from backend.config import Settings
from backend.ingestion.github_client import (
    GitHubClient,
    GitHubNotFoundError,
    GitHubRateLimitError,
    GitHubUpstreamError,
)
from backend.ingestion.url_parser import parse_github_url


def _make_settings(tmp_path: Path, **overrides) -> Settings:
    defaults = dict(
        github_token="test-token",
        database_path=tmp_path / "test.db",
        max_index_files=100,
        max_file_size_bytes=262_144,
        max_total_download_bytes=1_048_576,
        max_retries=1,
        max_subtree_requests=5,
    )
    defaults.update(overrides)
    return Settings(**defaults)


@pytest.mark.asyncio
async def test_metadata_languages_readme_and_file_content(tmp_path: Path) -> None:
    readme_b64 = base64.b64encode(b"# Sample Repo\nHello!").decode("ascii")
    manifest_b64 = base64.b64encode(b'{"name": "demo"}').decode("ascii")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("Authorization") == "Bearer test-token"
        if request.url.path == "/repos/octocat/hello-world":
            return httpx.Response(
                200,
                json={
                    "description": "My test repository",
                    "default_branch": "main",
                    "homepage": "https://example.com",
                    "topics": ["python", "api"],
                    "license": {"spdx_id": "MIT"},
                    "stargazers_count": 42,
                    "forks_count": 7,
                    "language": "Python",
                },
            )
        if request.url.path == "/repos/octocat/hello-world/commits/main":
            return httpx.Response(200, json={"sha": "abc123def456"})
        if request.url.path == "/repos/octocat/hello-world/languages":
            return httpx.Response(200, json={"Python": 12000, "JavaScript": 3000})
        if request.url.path == "/repos/octocat/hello-world/readme":
            assert request.url.params.get("ref") == "abc123def456"
            return httpx.Response(
                200,
                json={"path": "README.md", "encoding": "base64", "content": readme_b64, "size": 20},
            )
        if request.url.path == "/repos/octocat/hello-world/contents/package.json":
            assert request.url.params.get("ref") == "abc123def456"
            return httpx.Response(
                200,
                json={"encoding": "base64", "content": manifest_b64, "size": 16},
            )
        return httpx.Response(404)

    settings = _make_settings(tmp_path)
    identity = parse_github_url("https://github.com/octocat/hello-world")
    async with GitHubClient(settings, transport=httpx.MockTransport(handler)) as client:
        metadata = await client.get_repository_metadata(identity)
        assert metadata.commit_sha == "abc123def456"
        assert metadata.default_branch == "main"
        assert metadata.homepage_url == "https://example.com"
        assert metadata.license_spdx == "MIT"

        languages = await client.get_languages(identity)
        assert languages == {"Python": 12000, "JavaScript": 3000}

        readme, readme_path = await client.get_readme(identity, metadata.commit_sha)
        assert readme_path == "README.md"
        assert readme == "# Sample Repo\nHello!"

        content = await client.get_file_content(identity, "package.json", metadata.commit_sha)
        assert content == b'{"name": "demo"}'


@pytest.mark.asyncio
async def test_truncated_tree_falls_back_to_bounded_subtree_traversal(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/git/trees/rootsha"):
            if request.url.params.get("recursive") == "1":
                return httpx.Response(200, json={"truncated": True, "tree": []})
            return httpx.Response(
                200,
                json={
                    "truncated": False,
                    "tree": [
                        {"path": "README.md", "type": "blob", "size": 100, "sha": "s1"},
                        {"path": "src", "type": "tree", "sha": "srcsha"},
                        {"path": "docs", "type": "tree", "sha": "docssha"},
                    ],
                },
            )
        if path.endswith("/git/trees/srcsha"):
            return httpx.Response(
                200,
                json={
                    "truncated": False,
                    "tree": [
                        {"path": "main.py", "type": "blob", "size": 250, "sha": "s2"},
                    ],
                },
            )
        if path.endswith("/git/trees/docssha"):
            return httpx.Response(
                200,
                json={
                    "truncated": False,
                    "tree": [
                        {"path": "guide.md", "type": "blob", "size": 300, "sha": "s3"},
                    ],
                },
            )
        return httpx.Response(404)

    settings = _make_settings(tmp_path, max_subtree_requests=2)
    identity = parse_github_url("https://github.com/octocat/big-repo")
    async with GitHubClient(settings, transport=httpx.MockTransport(handler)) as client:
        result = await client.get_tree(identity, "rootsha")

    paths = {entry["path"] for entry in result.entries}
    assert "README.md" in paths
    assert "src/main.py" in paths
    assert result.truncated is True
    assert any("bounded subtree" in note.lower() for note in result.limitations)


@pytest.mark.asyncio
async def test_not_found_and_rate_limit_errors(tmp_path: Path) -> None:
    def not_found_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"message": "Not Found"})

    def rate_limit_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403,
            headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1999999999"},
            json={"message": "API rate limit exceeded"},
        )

    def upstream_error_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(502, json={"message": "Bad Gateway"})

    settings = _make_settings(tmp_path, github_token=None, max_retries=0)
    identity = parse_github_url("https://github.com/octocat/missing")

    async with GitHubClient(settings, transport=httpx.MockTransport(not_found_handler)) as client:
        with pytest.raises(GitHubNotFoundError):
            await client.get_repository_metadata(identity)

    async with GitHubClient(settings, transport=httpx.MockTransport(rate_limit_handler)) as client:
        with pytest.raises(GitHubRateLimitError) as exc_info:
            await client.get_repository_metadata(identity)
        assert exc_info.value.reset_at == "1999999999"

    async with GitHubClient(settings, transport=httpx.MockTransport(upstream_error_handler)) as client:
        with pytest.raises(GitHubUpstreamError):
            await client.get_repository_metadata(identity)


@pytest.mark.asyncio
async def test_private_repository_stops_before_commit_or_source_request(tmp_path):
    from backend.ingestion.github_client import GitHubPrivateRepositoryError
    requests=[]
    def handler(request):
        requests.append(request.url.path)
        return httpx.Response(200,json={"private":True,"default_branch":"main"})
    async with GitHubClient(_make_settings(tmp_path),transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(GitHubPrivateRepositoryError):
            await client.get_repository_metadata(parse_github_url("https://github.com/example/private"))
    assert requests==["/repos/example/private"]
