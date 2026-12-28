"""Application service coordinating repository URL parsing, caching, and indexing."""

from __future__ import annotations

import httpx

from backend.config import Settings
from backend.ingestion.github_client import GitHubClient
from backend.ingestion.repository_indexer import RepositoryIndexer
from backend.ingestion.url_parser import parse_github_url
from backend.models.repository import RepositoryProfile, Technology
from backend.storage.database import RepositoryDatabase


class RepositoryService:
    """High-level orchestration service for repository ingestion and cache reuse."""

    def __init__(
        self,
        settings: Settings,
        database: RepositoryDatabase,
        *,
        github_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._settings = settings
        self._database = database
        self._github_transport = github_transport

    async def index_repository(
        self,
        raw_url: str,
        *,
        force_refresh: bool = False,
    ) -> RepositoryProfile:
        """Validate URL, check commit-SHA cache, and index only when needed."""
        identity = parse_github_url(raw_url)

        async with GitHubClient(self._settings, transport=self._github_transport) as client:
            metadata = await client.get_repository_metadata(identity)

            if not force_refresh:
                cached = self._database.get_profile_by_commit(
                    identity.owner, identity.repo, metadata.commit_sha
                )
                if cached is not None:
                    return cached

            indexer = RepositoryIndexer(self._settings, client)
            profile = await indexer.index_repository(identity, preloaded_metadata=metadata)

        self._database.save_profile(profile)
        return profile

    def get_repository(self, owner: str, repo: str) -> RepositoryProfile | None:
        """Return the latest indexed profile for owner/repo if stored."""
        return self._database.get_latest_profile(owner, repo)

    def get_technologies(self, owner: str, repo: str) -> list[Technology] | None:
        """Return detected technologies for the latest indexed version of owner/repo."""
        return self._database.get_technologies(owner, repo)
