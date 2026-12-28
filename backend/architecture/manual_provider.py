"""Manual architecture import provider for Mermaid source and structured metadata."""

from __future__ import annotations

import hashlib

from backend.architecture.markdown_parser import (
    parse_mermaid_flowchart,
    sanitize_untrusted_mermaid,
)
from backend.models.architecture import (
    ArchitectureArtifact,
    ArchitectureProviderStatus,
    ManualArchitectureImportRequest,
    SourceReference,
    VersionVerificationStatus,
)
from backend.models.repository import RepositoryIdentity


def build_manual_artifact(
    identity: RepositoryIdentity,
    requested_commit_sha: str,
    payload: ManualArchitectureImportRequest,
) -> ArchitectureArtifact:
    """Create a normalized ArchitectureArtifact from user-imported Mermaid and/or metadata."""
    limitations: list[str] = []
    safe_mermaid: str | None = None
    components = list(payload.components)
    connections = list(payload.connections)

    if payload.mermaid_source:
        safe_mermaid, mermaid_notes = sanitize_untrusted_mermaid(payload.mermaid_source)
        limitations.extend(mermaid_notes)
        parsed = parse_mermaid_flowchart(safe_mermaid)
        if not components:
            components = parsed.components
        if not connections:
            connections = parsed.connections

    if not safe_mermaid and not components and not payload.explanation:
        raise ValueError(
            "Manual architecture import requires at least one of mermaid_source, components, or explanation."
        )

    # Deduplicate source references from components
    seen_paths: set[str] = set()
    source_refs: list[SourceReference] = []
    for comp in components:
        for ref in comp.source_references:
            if ref.path not in seen_paths:
                seen_paths.add(ref.path)
                source_refs.append(ref.model_copy())

    provider_sha = payload.provider_commit_sha.strip() if payload.provider_commit_sha else None
    if provider_sha:
        version_status = (
            VersionVerificationStatus.VERIFIED_MATCH
            if provider_sha.lower() == requested_commit_sha.lower()
            else VersionVerificationStatus.MISMATCH
        )
        if version_status == VersionVerificationStatus.MISMATCH:
            limitations.append(
                f"Imported artifact commit ({provider_sha}) does not match indexed commit ({requested_commit_sha})."
            )
    else:
        version_status = VersionVerificationStatus.UNKNOWN
        limitations.append(
            "Imported artifact did not declare a source commit SHA; version status is unknown."
        )

    raw_blob = safe_mermaid or payload.explanation or payload.model_dump_json()
    digest = hashlib.sha1(raw_blob.encode("utf-8", errors="replace")).hexdigest()[:12]

    return ArchitectureArtifact(
        artifact_id=f"arch:manual:{identity.owner.lower()}/{identity.repo.lower()}:{requested_commit_sha[:12]}:{digest}",
        identity=identity,
        requested_commit_sha=requested_commit_sha,
        provider_name="manual_import",
        provider_status=ArchitectureProviderStatus.MANUAL_IMPORT,
        provider_commit_sha=provider_sha,
        version_status=version_status,
        mermaid_source=safe_mermaid,
        explanation=payload.explanation,
        components=components,
        connections=connections,
        source_references=source_refs,
        raw_artifact=payload.mermaid_source or payload.explanation,
        raw_format="mermaid" if payload.mermaid_source else "manual_metadata",
        limitations=limitations,
    )
