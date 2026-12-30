"""Hosted GitDiagram client supporting verified MCP and Markdown interfaces."""

from __future__ import annotations

import hashlib
import json
from typing import Any
from urllib.parse import quote

import httpx

from backend.architecture.markdown_parser import parse_gitdiagram_markdown
from backend.architecture.provider import (
    ArchitectureProvider,
    ArchitectureProviderError,
    ArchitectureRateLimitError,
    ArchitectureResponseError,
)
from backend.config import Settings
from backend.models.architecture import (
    ArchitectureArtifact,
    ArchitectureProviderStatus,
    VersionVerificationStatus,
)
from backend.models.repository import RepositoryIdentity

_USER_AGENT = "RepoSketch-Architecture/0.2.0"


class GitDiagramClient(ArchitectureProvider):
    """Read-only client for GitDiagram's verified MCP server and Markdown endpoint.

    Never sends GitHub credentials to GitDiagram hosts.
    """

    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        mode: str | None = None,
    ) -> None:
        self._settings = settings
        self._transport = transport
        self._mode = (mode or settings.gitdiagram_provider or "auto").lower()

    @property
    def name(self) -> str:
        return "gitdiagram"

    async def fetch_architecture(
        self,
        identity: RepositoryIdentity,
        requested_commit_sha: str,
    ) -> ArchitectureArtifact:
        if self._mode == "disabled":
            return _unavailable_artifact(
                identity,
                requested_commit_sha,
                provider_name="gitdiagram",
                reason="GitDiagram provider is disabled by configuration.",
            )

        headers = {
            "User-Agent": _USER_AGENT,
        }
        timeout = httpx.Timeout(self._settings.gitdiagram_timeout_seconds)

        async with httpx.AsyncClient(
            headers=headers,
            timeout=timeout,
            transport=self._transport,
            follow_redirects=True,
        ) as client:
            if self._mode == "markdown":
                return await self._fetch_via_markdown(client, identity, requested_commit_sha)

            if self._mode == "mcp":
                return await self._fetch_via_mcp(client, identity, requested_commit_sha)

            # Default "auto": prefer structured MCP, fall back to Markdown on provider/parse errors.
            try:
                return await self._fetch_via_mcp(client, identity, requested_commit_sha)
            except ArchitectureRateLimitError:
                raise
            except ArchitectureProviderError as mcp_err:
                try:
                    artifact = await self._fetch_via_markdown(client, identity, requested_commit_sha)
                    artifact.limitations.append(
                        f"MCP retrieval failed ({mcp_err}); fell back to Markdown endpoint."
                    )
                    return artifact
                except ArchitectureRateLimitError:
                    raise
                except ArchitectureProviderError as md_err:
                    raise ArchitectureProviderError(
                        f"GitDiagram MCP failed ({mcp_err}) and Markdown fallback failed ({md_err})."
                    ) from md_err

    async def _fetch_via_mcp(
        self,
        client: httpx.AsyncClient,
        identity: RepositoryIdentity,
        requested_commit_sha: str,
    ) -> ArchitectureArtifact:
        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "get_repository_diagram",
                "arguments": {"repository": identity.full_name},
            },
        }
        try:
            response = await client.post(
                self._settings.gitdiagram_mcp_url,
                json=payload,
                headers={"Accept": "application/json, text/event-stream"},
            )
        except httpx.TimeoutException as exc:
            raise ArchitectureProviderError(f"GitDiagram MCP request timed out: {exc}") from exc
        except httpx.TransportError as exc:
            raise ArchitectureProviderError(f"GitDiagram MCP transport error: {exc}") from exc

        if response.status_code == 429:
            raise ArchitectureRateLimitError("GitDiagram MCP rate limit exceeded.")
        if response.status_code >= 400:
            raise ArchitectureProviderError(
                f"GitDiagram MCP returned HTTP {response.status_code}."
            )

        body_bytes = response.content
        if len(body_bytes) > self._settings.max_architecture_response_bytes:
            raise ArchitectureResponseError(
                f"GitDiagram MCP response exceeded MAX_ARCHITECTURE_RESPONSE_BYTES="
                f"{self._settings.max_architecture_response_bytes}."
            )

        rpc_data = _parse_mcp_response(body_bytes.decode("utf-8", errors="replace"))
        if "error" in rpc_data:
            raise ArchitectureResponseError(f"GitDiagram MCP error: {rpc_data['error']}")

        result = rpc_data.get("result")
        if not isinstance(result, dict):
            raise ArchitectureResponseError("GitDiagram MCP response missing 'result' object.")

        meta = (result.get("_meta") or {}).get("com.gitdiagram/diagram")
        if not isinstance(meta, dict):
            raise ArchitectureResponseError(
                "GitDiagram MCP response missing '_meta[\"com.gitdiagram/diagram\"]'."
            )

        status = str(meta.get("status") or "").lower()
        diagram_url = meta.get("diagramUrl") if isinstance(meta.get("diagramUrl"), str) else None

        if status == "missing":
            return _unavailable_artifact(
                identity,
                requested_commit_sha,
                provider_name="gitdiagram_mcp",
                provider_url=diagram_url,
                reason=f"GitDiagram has no pre-generated diagram for {identity.full_name} yet.",
            )

        if status != "found":
            raise ArchitectureResponseError(f"Unexpected GitDiagram diagram status: '{status}'.")

        content_items = result.get("content") or []
        markdown_text = ""
        if isinstance(content_items, list) and content_items:
            first = content_items[0]
            if isinstance(first, dict) and isinstance(first.get("text"), str):
                markdown_text = first["text"]

        fallback_mermaid = meta.get("mermaid") if isinstance(meta.get("mermaid"), str) else None
        if not markdown_text and not fallback_mermaid:
            raise ArchitectureResponseError(
                "GitDiagram MCP reported status='found' but returned no diagram content."
            )

        parsed = parse_gitdiagram_markdown(markdown_text, fallback_mermaid=fallback_mermaid)
        limitations = list(parsed.limitations)
        limitations.append(
            "Hosted GitDiagram artifact does not report a source commit SHA; "
            "version match against the indexed commit is unknown."
        )

        raw_str = markdown_text or fallback_mermaid or ""
        return ArchitectureArtifact(
            artifact_id=_make_artifact_id("gitdiagram_mcp", identity, requested_commit_sha, raw_str),
            identity=identity,
            requested_commit_sha=requested_commit_sha,
            provider_name="gitdiagram_mcp",
            provider_status=ArchitectureProviderStatus.AVAILABLE,
            provider_commit_sha=None,
            provider_updated_at=parsed.provider_updated_at,
            provider_url=diagram_url or f"{self._settings.gitdiagram_base_url}/{identity.full_name}",
            version_status=VersionVerificationStatus.UNKNOWN,
            mermaid_source=parsed.mermaid_source,
            explanation=parsed.explanation,
            components=parsed.components,
            connections=parsed.connections,
            source_references=parsed.source_references,
            raw_artifact=raw_str,
            raw_format="mcp_markdown",
            limitations=limitations,
        )

    async def _fetch_via_markdown(
        self,
        client: httpx.AsyncClient,
        identity: RepositoryIdentity,
        requested_commit_sha: str,
    ) -> ArchitectureArtifact:
        md_url = (
            f"{self._settings.gitdiagram_base_url}/"
            f"{quote(identity.owner, safe='')}/{quote(identity.repo, safe='')}.md"
        )
        try:
            response = await client.get(md_url)
        except httpx.TimeoutException as exc:
            raise ArchitectureProviderError(f"GitDiagram Markdown request timed out: {exc}") from exc
        except httpx.TransportError as exc:
            raise ArchitectureProviderError(f"GitDiagram Markdown transport error: {exc}") from exc

        if response.status_code == 404:
            return _unavailable_artifact(
                identity,
                requested_commit_sha,
                provider_name="gitdiagram_markdown",
                provider_url=f"{self._settings.gitdiagram_base_url}/{identity.full_name}",
                reason=f"GitDiagram has no stored Markdown diagram for {identity.full_name} yet.",
            )
        if response.status_code == 429:
            raise ArchitectureRateLimitError("GitDiagram Markdown rate limit exceeded.")
        if response.status_code >= 400:
            raise ArchitectureProviderError(
                f"GitDiagram Markdown endpoint returned HTTP {response.status_code}."
            )

        body_bytes = response.content
        if len(body_bytes) > self._settings.max_architecture_response_bytes:
            raise ArchitectureResponseError(
                f"GitDiagram Markdown response exceeded MAX_ARCHITECTURE_RESPONSE_BYTES="
                f"{self._settings.max_architecture_response_bytes}."
            )

        markdown_text = body_bytes.decode("utf-8", errors="replace")
        if "no stored diagram" in markdown_text.lower() or "no diagram" in markdown_text.lower()[:250]:
            return _unavailable_artifact(
                identity,
                requested_commit_sha,
                provider_name="gitdiagram_markdown",
                provider_url=f"{self._settings.gitdiagram_base_url}/{identity.full_name}",
                reason=f"GitDiagram has no stored diagram for {identity.full_name} yet.",
            )

        parsed = parse_gitdiagram_markdown(markdown_text)
        if not parsed.mermaid_source and not parsed.components:
            raise ArchitectureResponseError(
                "GitDiagram Markdown response did not contain a Mermaid diagram or components."
            )

        limitations = list(parsed.limitations)
        limitations.append(
            "Hosted GitDiagram Markdown artifact does not report a source commit SHA; "
            "version match against the indexed commit is unknown."
        )

        return ArchitectureArtifact(
            artifact_id=_make_artifact_id("gitdiagram_markdown", identity, requested_commit_sha, markdown_text),
            identity=identity,
            requested_commit_sha=requested_commit_sha,
            provider_name="gitdiagram_markdown",
            provider_status=ArchitectureProviderStatus.AVAILABLE,
            provider_commit_sha=None,
            provider_updated_at=parsed.provider_updated_at,
            provider_url=md_url,
            version_status=VersionVerificationStatus.UNKNOWN,
            mermaid_source=parsed.mermaid_source,
            explanation=parsed.explanation,
            components=parsed.components,
            connections=parsed.connections,
            source_references=parsed.source_references,
            raw_artifact=markdown_text,
            raw_format="markdown",
            limitations=limitations,
        )


def _parse_mcp_response(text: str) -> dict[str, Any]:
    """Parse either an SSE `data:` frame or plain JSON response from an MCP endpoint."""
    stripped = text.strip()
    if not stripped:
        raise ArchitectureResponseError("GitDiagram MCP returned an empty response body.")

    for line in stripped.splitlines():
        if line.startswith("data: "):
            payload = line[6:].strip()
            try:
                data = json.loads(payload)
            except json.JSONDecodeError as exc:
                raise ArchitectureResponseError(f"Malformed JSON in MCP SSE stream: {exc}") from exc
            if isinstance(data, dict):
                return data

    try:
        data = json.loads(stripped)
    except json.JSONDecodeError as exc:
        raise ArchitectureResponseError(f"Malformed JSON from GitDiagram MCP: {exc}") from exc
    if not isinstance(data, dict):
        raise ArchitectureResponseError("GitDiagram MCP JSON payload is not an object.")
    return data


def _make_artifact_id(
    provider_name: str,
    identity: RepositoryIdentity,
    commit_sha: str,
    raw_content: str,
) -> str:
    content_hash = hashlib.sha1(raw_content.encode("utf-8", errors="replace")).hexdigest()[:12]
    return f"arch:{provider_name}:{identity.owner.lower()}/{identity.repo.lower()}:{commit_sha[:12]}:{content_hash}"


def _unavailable_artifact(
    identity: RepositoryIdentity,
    requested_commit_sha: str,
    *,
    provider_name: str,
    reason: str,
    provider_url: str | None = None,
) -> ArchitectureArtifact:
    return ArchitectureArtifact(
        artifact_id=f"arch:{provider_name}:{identity.owner.lower()}/{identity.repo.lower()}:{requested_commit_sha[:12]}:unavailable",
        identity=identity,
        requested_commit_sha=requested_commit_sha,
        provider_name=provider_name,
        provider_status=ArchitectureProviderStatus.UNAVAILABLE,
        provider_url=provider_url,
        version_status=VersionVerificationStatus.UNKNOWN,
        limitations=[reason],
    )
