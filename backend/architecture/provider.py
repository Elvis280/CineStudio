"""Common provider interface and exceptions for architecture retrieval."""

from __future__ import annotations

from abc import ABC, abstractmethod

from backend.models.architecture import ArchitectureArtifact
from backend.models.repository import RepositoryIdentity


class ArchitectureProviderError(RuntimeError):
    """Base error for architecture provider failures."""


class ArchitectureRateLimitError(ArchitectureProviderError):
    """Raised when an upstream architecture provider rate-limits requests."""


class ArchitectureResponseError(ArchitectureProviderError):
    """Raised when an architecture provider returns malformed or oversized output."""


class ArchitectureProvider(ABC):
    """Abstract interface for hosted, manual, or future local architecture providers."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Stable identifier for this provider."""

    @abstractmethod
    async def fetch_architecture(
        self,
        identity: RepositoryIdentity,
        requested_commit_sha: str,
    ) -> ArchitectureArtifact:
        """Retrieve or construct an ArchitectureArtifact for the given repository commit."""
