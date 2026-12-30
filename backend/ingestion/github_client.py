"""Asynchronous GitHub REST API client with bounded retries and rate-limit handling."""

from __future__ import annotations

import asyncio
import base64
import logging
from collections import deque
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

import httpx

from backend.config import Settings
from backend.models.repository import RepositoryIdentity, RepositoryMetadata

logger = logging.getLogger(__name__)

_TRANSIENT_STATUS_CODES = frozenset({500, 502, 503, 504})
_USER_AGENT = "RepoSketch-Ingestion/0.1.0"


class GitHubClientError(RuntimeError):
    """Base error for GitHub API failures."""


class GitHubNotFoundError(GitHubClientError):
    """Raised when a repository, branch, or resource does not exist (HTTP 404)."""


class GitHubRateLimitError(GitHubClientError):
    """Raised when GitHub API rate limits are exhausted (HTTP 403/429)."""

    def __init__(self, message: str, reset_at: str | None = None) -> None:
        super().__init__(message)
        self.reset_at = reset_at


class GitHubUpstreamError(GitHubClientError):
    """Raised for upstream network failures, timeouts, or non-recoverable HTTP errors."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class GitHubPrivateRepositoryError(GitHubUpstreamError):
    def __init__(self):
        super().__init__("RepoSketch accepts public GitHub repositories only.", status_code=403)


@dataclass
class TreeFetchResult:
    """Result of fetching a repository Git tree at a resolved commit SHA."""

    entries: list[dict[str, Any]]
    truncated: bool = False
    limitations: list[str] = field(default_factory=list)


class GitHubClient:
    """Safe async client that communicates exclusively with the configured GitHub API base URL."""

    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._settings = settings
        headers: dict[str, str] = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": _USER_AGENT,
        }
        if settings.github_token:
            headers["Authorization"] = f"Bearer {settings.github_token}"

        self._client = httpx.AsyncClient(
            base_url=settings.github_api_base_url.rstrip("/"),
            headers=headers,
            timeout=httpx.Timeout(settings.request_timeout_seconds),
            transport=transport,
            follow_redirects=True,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> GitHubClient:
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        await self.aclose()

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        allow_not_found: bool = False,
    ) -> httpx.Response | None:
        if not path.startswith("/"):
            raise ValueError("GitHubClient only accepts relative API paths.")

        max_attempts = self._settings.max_retries + 1
        last_error: Exception | None = None

        for attempt in range(max_attempts):
            try:
                response = await self._client.request(method, path, params=params, headers=headers)
            except httpx.TimeoutException as exc:
                last_error = GitHubUpstreamError(
                    f"GitHub API request timed out for {path}: {exc}"
                )
                if attempt + 1 < max_attempts:
                    await asyncio.sleep(0.5 * (2**attempt))
                    continue
                raise last_error from exc
            except httpx.TransportError as exc:
                last_error = GitHubUpstreamError(
                    f"GitHub API transport error for {path}: {exc}"
                )
                if attempt + 1 < max_attempts:
                    await asyncio.sleep(0.5 * (2**attempt))
                    continue
                raise last_error from exc

            if response.status_code == 404:
                if allow_not_found:
                    return None
                raise GitHubNotFoundError(f"GitHub resource not found: {path}")

            if response.status_code in {403, 429}:
                remaining = response.headers.get("X-RateLimit-Remaining")
                reset_at = response.headers.get("X-RateLimit-Reset")
                if response.status_code == 429 or remaining == "0":
                    detail = (
                        f"GitHub API rate limit exceeded (reset={reset_at})."
                        if reset_at
                        else "GitHub API rate limit exceeded."
                    )
                    if not self._settings.is_github_authenticated:
                        detail += " Set GITHUB_TOKEN to increase rate limits."
                    raise GitHubRateLimitError(detail, reset_at=reset_at)

                # Secondary abuse limit or forbidden access
                body_message = _extract_error_message(response)
                raise GitHubUpstreamError(
                    f"GitHub API returned {response.status_code} for {path}: {body_message}",
                    status_code=response.status_code,
                )

            if response.status_code in _TRANSIENT_STATUS_CODES:
                last_error = GitHubUpstreamError(
                    f"GitHub API transient error {response.status_code} for {path}.",
                    status_code=response.status_code,
                )
                if attempt + 1 < max_attempts:
                    await asyncio.sleep(0.5 * (2**attempt))
                    continue
                raise last_error

            if response.status_code >= 400:
                body_message = _extract_error_message(response)
                raise GitHubUpstreamError(
                    f"GitHub API returned {response.status_code} for {path}: {body_message}",
                    status_code=response.status_code,
                )

            return response

        raise last_error or GitHubUpstreamError(f"GitHub API request failed for {path}.")

    async def get_repository_metadata(self, identity: RepositoryIdentity) -> RepositoryMetadata:
        """Fetch repository metadata and resolve the default branch's current commit SHA."""
        repo_path = f"/repos/{quote(identity.owner, safe='')}/{quote(identity.repo, safe='')}"
        response = await self._request("GET", repo_path)
        assert response is not None
        try:
            data = response.json()
        except ValueError as exc:
            raise GitHubUpstreamError("GitHub returned malformed repository metadata.") from exc
        if not isinstance(data, dict):
            raise GitHubUpstreamError("GitHub returned invalid repository metadata.")
        if data.get("private") is True:
            # Stop before branch, tree, README, source or external model access.
            raise GitHubPrivateRepositoryError()

        default_branch = data.get("default_branch") or "main"
        commit_sha = await self._resolve_branch_commit_sha(identity, default_branch)

        license_info = data.get("license")
        license_spdx = license_info.get("spdx_id") if isinstance(license_info, dict) else None
        if license_spdx == "NOASSERTION":
            license_spdx = None

        homepage_raw = data.get("homepage")
        homepage_url = homepage_raw.strip() if isinstance(homepage_raw, str) and homepage_raw.strip() else None

        return RepositoryMetadata(
            identity=identity,
            description=data.get("description"),
            default_branch=default_branch,
            commit_sha=commit_sha,
            homepage_url=homepage_url,
            topics=list(data.get("topics") or []),
            license_spdx=license_spdx,
            is_private=bool(data.get("private", False)),
            is_fork=bool(data.get("fork", False)),
            is_archived=bool(data.get("archived", False)),
            stargazers_count=int(data.get("stargazers_count") or 0),
            forks_count=int(data.get("forks_count") or 0),
            open_issues_count=int(data.get("open_issues_count") or 0),
            size_kb=int(data.get("size") or 0),
            primary_language=data.get("language"),
            pushed_at=data.get("pushed_at"),
            updated_at=data.get("updated_at"),
        )

    async def _resolve_branch_commit_sha(self, identity: RepositoryIdentity, branch: str) -> str:
        """Resolve a branch name to its immutable commit SHA."""
        branch_path = (
            f"/repos/{quote(identity.owner, safe='')}/{quote(identity.repo, safe='')}"
            f"/commits/{quote(branch, safe='')}"
        )
        response = await self._request("GET", branch_path)
        assert response is not None
        data = response.json()
        sha = data.get("sha")
        if not sha or not isinstance(sha, str):
            raise GitHubUpstreamError(
                f"Could not resolve commit SHA for branch '{branch}' in {identity.full_name}."
            )
        return sha

    async def get_languages(self, identity: RepositoryIdentity) -> dict[str, int]:
        """Fetch repository language byte statistics."""
        lang_path = (
            f"/repos/{quote(identity.owner, safe='')}/{quote(identity.repo, safe='')}/languages"
        )
        response = await self._request("GET", lang_path, allow_not_found=True)
        if response is None:
            return {}
        data = response.json()
        if not isinstance(data, dict):
            return {}
        return {str(k): int(v) for k, v in data.items() if isinstance(v, (int, float))}

    async def get_readme(
        self,
        identity: RepositoryIdentity,
        commit_sha: str,
        *,
        max_size_bytes: int | None = None,
    ) -> tuple[str | None, str | None]:
        """Fetch README content and repository path at the resolved commit SHA."""
        readme_path = (
            f"/repos/{quote(identity.owner, safe='')}/{quote(identity.repo, safe='')}/readme"
        )
        response = await self._request(
            "GET",
            readme_path,
            params={"ref": commit_sha},
            allow_not_found=True,
        )
        if response is None:
            return None, None

        data = response.json()
        repo_path = data.get("path")
        limit = max_size_bytes or self._settings.max_file_size_bytes
        raw_bytes = _decode_content_payload(data, limit)
        if raw_bytes is None:
            return None, repo_path
        return raw_bytes.decode("utf-8", errors="replace"), repo_path

    async def get_tree(
        self,
        identity: RepositoryIdentity,
        commit_sha: str,
        *,
        max_files: int | None = None,
        max_subtree_requests: int | None = None,
    ) -> TreeFetchResult:
        """Fetch the repository Git tree at commit_sha.

        If GitHub reports `truncated=True`, falls back to bounded BFS subtree
        traversal and explicitly reports partial indexing if limits are reached.
        """
        file_limit = max_files or self._settings.max_index_files
        subtree_limit = max_subtree_requests or self._settings.max_subtree_requests
        base_tree = (
            f"/repos/{quote(identity.owner, safe='')}/{quote(identity.repo, safe='')}/git/trees"
        )

        response = await self._request(
            "GET",
            f"{base_tree}/{quote(commit_sha, safe='')}",
            params={"recursive": "1"},
        )
        assert response is not None
        data = response.json()

        raw_entries = list(data.get("tree") or [])
        truncated = bool(data.get("truncated", False))
        limitations: list[str] = []

        if not truncated:
            blobs = [entry for entry in raw_entries if entry.get("type") == "blob"]
            if len(blobs) > file_limit:
                limitations.append(
                    f"File index capped at MAX_INDEX_FILES={file_limit} (discovered {len(blobs)} files)."
                )
                return TreeFetchResult(entries=blobs[:file_limit], truncated=True, limitations=limitations)
            return TreeFetchResult(entries=blobs, truncated=False, limitations=limitations)

        # Bounded subtree traversal for truncated recursive trees.
        limitations.append(
            "GitHub returned a truncated recursive tree; performed bounded subtree traversal."
        )
        seen_paths: set[str] = set()
        blobs: list[dict[str, Any]] = []
        queue: deque[tuple[str, str]] = deque([("", commit_sha)])
        requests_used = 0
        incomplete = False

        while queue and requests_used < subtree_limit and len(blobs) < file_limit:
            prefix, tree_sha = queue.popleft()
            requests_used += 1
            sub_resp = await self._request(
                "GET",
                f"{base_tree}/{quote(tree_sha, safe='')}",
                allow_not_found=True,
            )
            if sub_resp is None:
                incomplete = True
                continue
            sub_data = sub_resp.json()
            if sub_data.get("truncated"):
                incomplete = True
            for entry in sub_data.get("tree") or []:
                entry_path = entry.get("path")
                if not entry_path:
                    continue
                full_path = f"{prefix}/{entry_path}" if prefix else entry_path
                if entry.get("type") == "tree":
                    sha = entry.get("sha")
                    if sha:
                        queue.append((full_path, sha))
                elif entry.get("type") == "blob":
                    if full_path in seen_paths:
                        continue
                    seen_paths.add(full_path)
                    merged = dict(entry)
                    merged["path"] = full_path
                    blobs.append(merged)
                    if len(blobs) >= file_limit:
                        incomplete = True
                        break

        if queue:
            incomplete = True
            limitations.append(
                f"Partial tree indexing: reached bounded subtree limit ({subtree_limit} requests) "
                f"or file limit ({file_limit} files)."
            )
        elif incomplete:
            limitations.append("Partial tree indexing: one or more subtrees were truncated or unreadable.")

        return TreeFetchResult(entries=blobs, truncated=incomplete, limitations=limitations)

    async def get_file_content(
        self,
        identity: RepositoryIdentity,
        path: str,
        commit_sha: str,
        *,
        max_size_bytes: int | None = None,
    ) -> bytes | None:
        """Fetch raw file bytes at the resolved commit SHA within max_size_bytes."""
        limit = max_size_bytes or self._settings.max_file_size_bytes
        encoded_path = "/".join(quote(segment, safe="") for segment in path.split("/"))
        content_path = (
            f"/repos/{quote(identity.owner, safe='')}/{quote(identity.repo, safe='')}"
            f"/contents/{encoded_path}"
        )
        response = await self._request(
            "GET",
            content_path,
            params={"ref": commit_sha},
            allow_not_found=True,
        )
        if response is None:
            return None

        data = response.json()
        if not isinstance(data, dict):
            return None
        size = data.get("size")
        if isinstance(size, int) and size > limit:
            return None

        return _decode_content_payload(data, limit)


def _decode_content_payload(data: dict[str, Any], max_size_bytes: int) -> bytes | None:
    content = data.get("content")
    encoding = (data.get("encoding") or "").lower()
    if not isinstance(content, str):
        return None
    if encoding == "base64":
        try:
            decoded = base64.b64decode(content.encode("ascii"), validate=False)
        except Exception as exc:
            logger.debug("GitHub content decode failed: %s", type(exc).__name__)
            return None
        if len(decoded) > max_size_bytes:
            return None
        return decoded
    encoded = content.encode("utf-8")
    if len(encoded) > max_size_bytes:
        return None
    return encoded


def _extract_error_message(response: httpx.Response) -> str:
    try:
        payload = response.json()
        if isinstance(payload, dict) and payload.get("message"):
            return str(payload["message"])
    except Exception as exc:
        logger.debug("GitHub error response parse failed: %s", type(exc).__name__)
    return response.text[:200] if response.text else "unknown error"
