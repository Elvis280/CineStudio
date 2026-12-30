"""Orchestrates GitHub fetching, file filtering, technology detection, and profiling."""

from __future__ import annotations

import asyncio
import re
from pathlib import PurePosixPath
from urllib.parse import urlsplit

from backend.analysis.technology_detector import TechnologyDetector
from backend.config import Settings
from backend.ingestion.file_filter import DownloadBudget, classify_and_filter_entry
from backend.ingestion.github_client import GitHubClient
from backend.models.repository import (
    IndexingStatus,
    RepositoryFile,
    RepositoryIdentity,
    RepositoryProfile,
)

_URL_RE = re.compile(r"https?://[^\s<>()\[\]\"']+")
_IGNORED_URL_HOSTS = frozenset(
    {
        "github.com",
        "www.github.com",
        "raw.githubusercontent.com",
        "user-images.githubusercontent.com",
        "img.shields.io",
        "shields.io",
        "badge.fury.io",
        "badges.gitter.im",
        "codecov.io",
        "coveralls.io",
        "travis-ci.org",
        "travis-ci.com",
        "circleci.com",
        "opensource.org",
        "creativecommons.org",
    }
)
_DEPLOY_HINT_RE = re.compile(r"(live|demo|website|app|deploy|homepage|docs|documentation)", re.IGNORECASE)


class RepositoryIndexer:
    """Indexes a public GitHub repository into a structured RepositoryProfile."""

    def __init__(
        self,
        settings: Settings,
        github_client: GitHubClient,
        technology_detector: TechnologyDetector | None = None,
    ) -> None:
        self._settings = settings
        self._client = github_client
        self._detector = technology_detector or TechnologyDetector()

    async def index_repository(
        self,
        identity: RepositoryIdentity,
        *,
        preloaded_metadata=None,
    ) -> RepositoryProfile:
        """Fetch repository data at an immutable commit SHA and build a RepositoryProfile."""
        metadata = preloaded_metadata or await self._client.get_repository_metadata(identity)
        commit_sha = metadata.commit_sha

        reads = [
            asyncio.create_task(self._client.get_languages(identity)),
            asyncio.create_task(self._client.get_readme(
                identity, commit_sha, max_size_bytes=self._settings.max_file_size_bytes)),
            asyncio.create_task(self._client.get_tree(
                identity, commit_sha, max_files=self._settings.max_index_files,
                max_subtree_requests=self._settings.max_subtree_requests)),
        ]
        try:
            languages, (readme_text, readme_path), tree_result = await asyncio.gather(*reads)
        finally:
            for task in reads:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*reads, return_exceptions=True)
        limitations = list(tree_result.limitations)

        files: list[RepositoryFile] = []
        included_count = 0
        excluded_count = 0

        for entry in tree_result.entries:
            path = entry.get("path")
            if not isinstance(path, str) or not path:
                continue
            repo_file = classify_and_filter_entry(
                path=path,
                size=entry.get("size") if isinstance(entry.get("size"), int) else None,
                sha=entry.get("sha") if isinstance(entry.get("sha"), str) else None,
                entry_type=str(entry.get("type") or "blob"),
                max_file_size_bytes=self._settings.max_file_size_bytes,
            )
            if repo_file.included:
                included_count += 1
            else:
                excluded_count += 1
            files.append(repo_file)

        budget = DownloadBudget(
            max_file_size_bytes=self._settings.max_file_size_bytes,
            max_total_download_bytes=self._settings.max_total_download_bytes,
        )
        if readme_text is not None:
            budget.reserve(min(len(readme_text.encode("utf-8")), self._settings.max_file_size_bytes))

        manifest_candidates = sorted(
            [f for f in files if f.included and (f.is_manifest or f.is_config)],
            key=lambda f: (len(PurePosixPath(f.path).parts), f.path),
        )
        manifest_contents: dict[str, str] = {}
        manifest_downloads = 0
        for repo_file in manifest_candidates:
            if manifest_downloads >= self._settings.max_manifest_downloads:
                limitations.append(
                    f"Manifest/config download cap reached ({self._settings.max_manifest_downloads} files)."
                )
                break
            if not budget.can_download(repo_file.size):
                limitations.append(
                    f"Skipped {repo_file.path} due to download size budget."
                )
                continue
            raw = await self._client.get_file_content(
                identity,
                repo_file.path,
                commit_sha,
                max_size_bytes=self._settings.max_file_size_bytes,
            )
            if raw is None:
                continue
            if not budget.reserve(len(raw)):
                limitations.append(f"Download budget exceeded while storing {repo_file.path}.")
                break
            manifest_downloads += 1
            repo_file.content_downloaded = True
            manifest_contents[repo_file.path] = raw.decode("utf-8", errors="replace")

        # Download a bounded set of entrypoint source files to confirm actual imports.
        source_candidates = sorted(
            [
                f
                for f in files
                if f.included
                and f.is_entrypoint
                and not f.content_downloaded
                and f.extension in {".py", ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".go", ".rs"}
            ],
            key=lambda f: (len(PurePosixPath(f.path).parts), f.path),
        )
        source_contents: dict[str, str] = {}
        source_probes = 0
        for repo_file in source_candidates:
            if source_probes >= self._settings.max_source_probes:
                break
            if not budget.can_download(repo_file.size):
                continue
            raw = await self._client.get_file_content(
                identity,
                repo_file.path,
                commit_sha,
                max_size_bytes=self._settings.max_file_size_bytes,
            )
            if raw is None:
                continue
            if not budget.reserve(len(raw)):
                break
            source_probes += 1
            repo_file.content_downloaded = True
            source_contents[repo_file.path] = raw.decode("utf-8", errors="replace")

        technologies = self._detector.detect(
            manifest_contents=manifest_contents,
            languages=languages,
            source_contents=source_contents,
        )

        deployment_urls = _extract_deployment_urls(metadata.homepage_url, readme_text)

        if readme_text is None:
            limitations.append("README file was not found or exceeded size limits.")
        if not manifest_contents:
            limitations.append("No supported dependency manifests or Docker configuration files were downloaded.")

        status = IndexingStatus.PARTIAL if tree_result.truncated else IndexingStatus.COMPLETE

        return RepositoryProfile(
            identity=identity,
            commit_sha=commit_sha,
            status=status,
            description=metadata.description,
            metadata=metadata,
            readme=readme_text,
            readme_path=readme_path,
            files=files,
            technologies=technologies,
            languages=languages,
            deployment_urls=deployment_urls,
            limitations=limitations,
            tree_truncated=tree_result.truncated,
            total_files_discovered=len(files),
            files_included=included_count,
            files_excluded=excluded_count,
            files_downloaded=budget.files_downloaded,
            bytes_downloaded=budget.bytes_used,
            from_cache=False,
        )


def _extract_deployment_urls(homepage_url: str | None, readme_text: str | None) -> list[str]:
    """Collect candidate deployment/homepage URLs deterministically."""
    candidates: list[str] = []
    seen: set[str] = set()

    def _add(url: str) -> None:
        cleaned = url.rstrip(".,);:]")
        parsed = urlsplit(cleaned)
        if parsed.scheme not in {"http", "https"}:
            return
        host = (parsed.hostname or "").lower()
        if not host or host in _IGNORED_URL_HOSTS:
            return
        if cleaned not in seen:
            seen.add(cleaned)
            candidates.append(cleaned)

    if homepage_url:
        _add(homepage_url)

    if readme_text:
        for line in readme_text.splitlines():
            if not _DEPLOY_HINT_RE.search(line):
                continue
            for match in _URL_RE.findall(line):
                _add(match)
                if len(candidates) >= 10:
                    return candidates

    return candidates
