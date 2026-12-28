"""Normalized evidence registry schemas for grounded storytelling."""

from __future__ import annotations

import hashlib
from enum import Enum

from pydantic import BaseModel, Field

from backend.models.architecture import VersionVerificationStatus
from backend.models.repository import RepositoryIdentity


class EvidenceKind(str, Enum):
    """Source classification for every factual claim in a storyboard."""

    DIRECTLY_OBSERVED_SOURCE = "directly_observed_source"
    DECLARED_DEPENDENCY = "declared_dependency"
    DOCUMENTATION_STATEMENT = "documentation_statement"
    GITDIAGRAM_INFERRED = "gitdiagram_inferred"
    USER_IMPORTED_ARCHITECTURE = "user_imported_architecture"
    UNRESOLVED_CLAIM = "unresolved_claim"


class EvidenceRecord(BaseModel):
    """A single verifiable (or explicitly unresolved) unit of repository evidence."""

    evidence_id: str
    identity: RepositoryIdentity
    commit_sha: str
    source_path: str | None = None
    line_start: int | None = Field(default=None, ge=1)
    line_end: int | None = Field(default=None, ge=1)
    excerpt: str | None = None
    excerpt_hash: str | None = None
    classification: EvidenceKind
    provider_provenance: str
    version_status: VersionVerificationStatus = VersionVerificationStatus.UNKNOWN
    validated_against_index: bool = False
    summary: str


class EvidenceReference(BaseModel):
    """Reference from a storyboard scene or narration segment to an EvidenceRecord."""

    evidence_id: str
    classification: EvidenceKind | None = None
    note: str | None = None


class EvidenceRegistry(BaseModel):
    """Versioned collection of evidence records for a generation run."""

    identity: RepositoryIdentity
    commit_sha: str
    records: list[EvidenceRecord] = Field(default_factory=list)

    def has_id(self, evidence_id: str) -> bool:
        return any(r.evidence_id == evidence_id for r in self.records)

    def get(self, evidence_id: str) -> EvidenceRecord | None:
        for r in self.records:
            if r.evidence_id == evidence_id:
                return r
        return None

    def all_ids(self) -> set[str]:
        return {r.evidence_id for r in self.records}


def compute_excerpt_hash(excerpt: str | None) -> str | None:
    if not excerpt:
        return None
    return hashlib.sha1(excerpt.encode("utf-8", errors="replace")).hexdigest()[:16]


def make_evidence_id(
    kind: EvidenceKind,
    key: str,
    commit_sha: str,
) -> str:
    raw = f"{kind.value}|{key.strip().lower()}|{commit_sha}"
    digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:10]
    prefix = kind.value.split("_", 1)[0]
    return f"ev:{prefix}:{digest}"
