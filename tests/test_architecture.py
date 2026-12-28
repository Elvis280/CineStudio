"""Tests for GitDiagram client, manual import, sanitization, and source reference validation."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from backend.architecture.architecture_service import validate_source_references
from backend.architecture.gitdiagram_client import GitDiagramClient
from backend.architecture.manual_provider import build_manual_artifact
from backend.architecture.markdown_parser import sanitize_untrusted_mermaid
from backend.architecture.provider import (
    ArchitectureProviderError,
    ArchitectureRateLimitError,
    ArchitectureResponseError,
)
from backend.config import Settings
from backend.models.architecture import (
    ArchitectureProviderStatus,
    ManualArchitectureImportRequest,
    VersionVerificationStatus,
)
from backend.models.repository import (
    RepositoryFile,
    RepositoryIdentity,
    RepositoryMetadata,
    RepositoryProfile,
)

_SAMPLE_MCP_MARKDOWN = """# Architecture of pallets/flask (GitDiagram)

## Explanation
Flask routes WSGI requests through application and blueprint handlers.

## Components (2)
### Core
- **Flask Application** (`src/flask/app.py`): Main WSGI app object.
- **Ghost Module** (`src/does_not_exist.py`): Nonexistent file reference.

## Connections (1)
- Flask Application -> Ghost Module: delegates

## Mermaid diagram
```mermaid
flowchart TD
  app["Flask Application"] --> ghost["Ghost Module"]
  click app "javascript:alert(1)"
```
"""


def _settings(tmp_path: Path, **overrides) -> Settings:
    defaults = dict(
        github_token="super-secret-gh-token",
        database_path=tmp_path / "arch.db",
        max_index_files=1000,
        max_file_size_bytes=262_144,
        max_total_download_bytes=1_048_576,
    )
    defaults.update(overrides)
    return Settings(**defaults)


def _sample_profile() -> RepositoryProfile:
    identity = RepositoryIdentity(
        owner="pallets",
        repo="flask",
        canonical_url="https://github.com/pallets/flask",
    )
    return RepositoryProfile(
        identity=identity,
        commit_sha="commit-111",
        metadata=RepositoryMetadata(
            identity=identity,
            default_branch="main",
            commit_sha="commit-111",
        ),
        files=[
            RepositoryFile(path="src/flask/app.py", size=100, sha="a1"),
            RepositoryFile(path="src/flask/blueprints.py", size=80, sha="b1"),
            RepositoryFile(path="README.md", size=40, sha="r1", is_readme=True),
        ],
    )


@pytest.mark.asyncio
async def test_mcp_retrieval_never_leaks_github_token_and_sanitizes_mermaid(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        # Ensure GitHub credentials are never exposed to GitDiagram
        assert "authorization" not in {k.lower() for k in request.headers.keys()}
        assert request.url.path == "/mcp"
        sse = "event: message\ndata: " + json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "result": {
                    "_meta": {
                        "com.gitdiagram/diagram": {
                            "status": "found",
                            "repository": "pallets/flask",
                            "diagramUrl": "https://gitdiagram.com/pallets/flask",
                            "mermaid": "flowchart TD\n  a-->b",
                        }
                    },
                    "content": [{"type": "text", "text": _SAMPLE_MCP_MARKDOWN}],
                },
            }
        )
        return httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})

    profile = _sample_profile()
    client = GitDiagramClient(_settings(tmp_path), transport=httpx.MockTransport(handler), mode="mcp")
    artifact = await client.fetch_architecture(profile.identity, profile.commit_sha)
    validated = validate_source_references(artifact, profile)

    assert validated.provider_status == ArchitectureProviderStatus.AVAILABLE
    assert validated.version_status == VersionVerificationStatus.UNKNOWN
    assert validated.provider_commit_sha is None
    assert "click " not in (validated.mermaid_source or "").lower()
    assert len(validated.components) == 2

    refs_by_path = {r.path: r for r in validated.source_references}
    assert refs_by_path["src/flask/app.py"].validated is True
    assert refs_by_path["src/flask/app.py"].match_type == "exact_file"
    assert refs_by_path["src/does_not_exist.py"].validated is False
    assert refs_by_path["src/does_not_exist.py"].match_type == "unverified"


@pytest.mark.asyncio
async def test_missing_diagram_and_provider_errors(tmp_path: Path) -> None:
    profile = _sample_profile()

    def missing_mcp(request: httpx.Request) -> httpx.Response:
        sse = "data: " + json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "result": {
                    "_meta": {
                        "com.gitdiagram/diagram": {
                            "status": "missing",
                            "repository": "pallets/flask",
                            "diagramUrl": "https://gitdiagram.com/pallets/flask",
                        }
                    },
                    "content": [{"type": "text", "text": "No diagram yet."}],
                },
            }
        )
        return httpx.Response(200, text=sse)

    c_missing = GitDiagramClient(_settings(tmp_path), transport=httpx.MockTransport(missing_mcp), mode="mcp")
    art = await c_missing.fetch_architecture(profile.identity, profile.commit_sha)
    assert art.provider_status == ArchitectureProviderStatus.UNAVAILABLE

    def rate_limited(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, text="Too Many Requests")

    c_rl = GitDiagramClient(_settings(tmp_path), transport=httpx.MockTransport(rate_limited), mode="auto")
    with pytest.raises(ArchitectureRateLimitError):
        await c_rl.fetch_architecture(profile.identity, profile.commit_sha)

    def malformed(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="not-json-at-all")

    c_bad = GitDiagramClient(_settings(tmp_path), transport=httpx.MockTransport(malformed), mode="mcp")
    with pytest.raises(ArchitectureResponseError):
        await c_bad.fetch_architecture(profile.identity, profile.commit_sha)

    def server_err(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="Service Unavailable")

    c_err = GitDiagramClient(_settings(tmp_path), transport=httpx.MockTransport(server_err), mode="markdown")
    with pytest.raises(ArchitectureProviderError):
        await c_err.fetch_architecture(profile.identity, profile.commit_sha)


@pytest.mark.asyncio
async def test_auto_falls_back_to_markdown_on_mcp_error(tmp_path: Path) -> None:
    profile = _sample_profile()
    md_body = """# pallets/flask architecture
> Architecture diagram (last updated 2026-12-22).

## Overview
Simple overview.

```mermaid
flowchart TD
  api["API<br/>[src/flask/app.py]"] --> bp["Blueprints<br/>[src/flask/blueprints.py]"]
```
"""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/mcp":
            return httpx.Response(503, text="MCP down")
        if request.url.path == "/pallets/flask.md":
            return httpx.Response(200, text=md_body)
        return httpx.Response(404)

    client = GitDiagramClient(_settings(tmp_path), transport=httpx.MockTransport(handler), mode="auto")
    art = await client.fetch_architecture(profile.identity, profile.commit_sha)
    assert art.provider_name == "gitdiagram_markdown"
    assert art.provider_updated_at == "2026-12-22"
    assert art.version_status == VersionVerificationStatus.UNKNOWN
    assert len(art.components) == 2
    assert len(art.connections) == 1
    assert any("fell back" in lim.lower() for lim in art.limitations)


def test_manual_import_version_status_and_sanitization() -> None:
    profile = _sample_profile()
    req_match = ManualArchitectureImportRequest(
        mermaid_source='flowchart TD\n  a["App [src/flask/app.py]"] --> b["BP [src/flask/blueprints.py]"]\n  click a "https://evil"\n<script>alert(1)</script>',
        provider_commit_sha="commit-111",
    )
    art_match = build_manual_artifact(profile.identity, profile.commit_sha, req_match)
    assert art_match.version_status == VersionVerificationStatus.VERIFIED_MATCH
    assert art_match.provider_status == ArchitectureProviderStatus.MANUAL_IMPORT
    assert "<script>" not in (art_match.mermaid_source or "").lower()
    assert "click " not in (art_match.mermaid_source or "").lower()

    req_mismatch = ManualArchitectureImportRequest(
        explanation="Older diagram",
        provider_commit_sha="older-sha-999",
    )
    art_mismatch = build_manual_artifact(profile.identity, profile.commit_sha, req_mismatch)
    assert art_mismatch.version_status == VersionVerificationStatus.MISMATCH

    req_unknown = ManualArchitectureImportRequest(explanation="No commit provided")
    art_unknown = build_manual_artifact(profile.identity, profile.commit_sha, req_unknown)
    assert art_unknown.version_status == VersionVerificationStatus.UNKNOWN

    cleaned, notes = sanitize_untrusted_mermaid("flowchart TD\n  a-->b\n  click a foo")
    assert "click" not in cleaned
    assert notes
