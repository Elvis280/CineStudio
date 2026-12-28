"""Bounded source file retrieval pinned to the indexed repository commit SHA."""

from __future__ import annotations

from dataclasses import dataclass, field

import httpx

from backend.config import Settings
from backend.ingestion.github_client import GitHubClient, GitHubClientError
from backend.models.repository import RepositoryProfile


@dataclass
class RetrievedSourceFile:
    """A single bounded source excerpt retrieved at the repository's indexed commit SHA."""

    path: str
    content: str
    line_start: int
    line_end: int
    byte_size: int
    truncated: bool = False


@dataclass
class SourceRetrievalResult:
    """Summary of bounded source retrieval for a generation run."""

    files: list[RetrievedSourceFile] = field(default_factory=list)
    bytes_fetched: int = 0
    limitations: list[str] = field(default_factory=list)


class SourceRetriever:
    """Fetches only necessary source files pinned to commit_sha within strict budgets."""

    def __init__(
        self,
        settings: Settings,
        *,
        github_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._settings = settings
        self._transport = github_transport

    async def retrieve_files(
        self,
        profile: RepositoryProfile,
        candidate_paths: list[str],
        *,
        max_excerpt_chars: int = 2400,
    ) -> SourceRetrievalResult:
        result = SourceRetrievalResult()
        indexed_paths = {f.path for f in profile.files if f.included}
        ordered_unique: list[str] = []
        seen: set[str] = set()
        for p in candidate_paths:
            if p in indexed_paths and p not in seen:
                seen.add(p)
                ordered_unique.append(p)

        limit_files = self._settings.max_source_files_per_generation
        if len(ordered_unique) > limit_files:
            result.limitations.append(
                f"Source retrieval capped at MAX_SOURCE_FILES_PER_GENERATION={limit_files} "
                f"(skipped {len(ordered_unique) - limit_files} candidate file(s))."
            )
            ordered_unique = ordered_unique[:limit_files]

        if not ordered_unique:
            return result

        max_bytes = self._settings.max_total_download_bytes
        try:
            async with GitHubClient(self._settings, transport=self._transport) as client:
                for path in ordered_unique:
                    if result.bytes_fetched >= max_bytes:
                        result.limitations.append(
                            f"Stopped source retrieval at byte limit ({max_bytes} bytes)."
                        )
                        break
                    raw = await client.get_file_content(
                        profile.identity,
                        path,
                        profile.commit_sha,
                        max_size_bytes=self._settings.max_file_size_bytes,
                    )
                    if raw is None:
                        continue
                    result.bytes_fetched += len(raw)
                    text = raw.decode("utf-8", errors="replace")
                    truncated = False
                    if len(text) > max_excerpt_chars:
                        text = text[:max_excerpt_chars]
                        truncated = True
                    line_count = max(1, len(text.splitlines()))
                    result.files.append(
                        RetrievedSourceFile(
                            path=path,
                            content=text,
                            line_start=1,
                            line_end=line_count,
                            byte_size=len(raw),
                            truncated=truncated,
                        )
                    )
        except GitHubClientError as exc:
            result.limitations.append(f"Source file retrieval incomplete: {exc}")

        return result
