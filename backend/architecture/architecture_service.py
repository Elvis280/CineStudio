"""Architecture orchestration: retrieval, source-reference validation, and persistence."""

from __future__ import annotations

from pathlib import PurePosixPath

import httpx

from backend.architecture.gitdiagram_client import GitDiagramClient
from backend.architecture.manual_provider import build_manual_artifact
from backend.config import Settings
from backend.models.architecture import (
    ArchitectureArtifact,
    ArchitectureProviderStatus,
    ManualArchitectureImportRequest,
    SourceReference,
    VersionVerificationStatus,
)
from backend.models.repository import RepositoryProfile
from backend.storage.database import RepositoryDatabase


def diagram_ready(artifact: ArchitectureArtifact | None) -> bool:
    """Only a usable diagram retrieved from GitDiagram can satisfy the video gate."""
    return bool(artifact and artifact.components and artifact.mermaid_source
                and artifact.provider_name in {"gitdiagram_mcp", "gitdiagram_markdown"}
                and artifact.provider_status == ArchitectureProviderStatus.AVAILABLE
                and artifact.version_status != VersionVerificationStatus.MISMATCH)


def validate_source_references(
    artifact: ArchitectureArtifact,
    profile: RepositoryProfile,
) -> ArchitectureArtifact:
    """Validate every SourceReference in an artifact against the indexed repository file tree."""
    file_paths = {f.path for f in profile.files}
    file_paths_lower = {f.path.lower(): f.path for f in profile.files}

    # Build directory prefix index
    dir_prefixes: set[str] = set()
    basename_map: dict[str, list[str]] = {}
    for path in file_paths:
        parts = PurePosixPath(path).parts
        for idx in range(1, len(parts)):
            dir_prefixes.add("/".join(parts[:idx]).lower())
        base = parts[-1].lower()
        basename_map.setdefault(base, []).append(path)

    def _validate(ref: SourceReference) -> SourceReference:
        norm = ref.path.strip().lstrip("./").rstrip("/").replace("\\", "/")
        norm_lower = norm.lower()
        if norm in file_paths:
            return SourceReference(path=norm, validated=True, match_type="exact_file")
        if norm_lower in file_paths_lower:
            return SourceReference(
                path=file_paths_lower[norm_lower],
                validated=True,
                match_type="exact_file",
            )
        if norm_lower in dir_prefixes:
            return SourceReference(
                path=norm,
                validated=True,
                match_type="directory_prefix",
            )
        matches = basename_map.get(PurePosixPath(norm).name.lower(), [])
        if len(matches) == 1:
            return SourceReference(
                path=matches[0],
                validated=True,
                match_type="basename_match",
                note=f"Matched unique file for reference '{ref.path}'",
            )
        return SourceReference(
            path=norm,
            validated=False,
            match_type="unverified",
            note="Path not found in indexed repository file tree.",
        )

    validated_components = []
    unverified_count = 0
    seen_all: dict[str, SourceReference] = {}

    for comp in artifact.components:
        new_refs = [_validate(r) for r in comp.source_references]
        for r in new_refs:
            if not r.validated:
                unverified_count += 1
            seen_all.setdefault(r.path, r)
        validated_components.append(comp.model_copy(update={"source_references": new_refs}))

    for r in artifact.source_references:
        vr = _validate(r)
        if vr.path not in seen_all:
            if not vr.validated:
                unverified_count += 1
            seen_all[vr.path] = vr

    limitations = list(artifact.limitations)
    if unverified_count > 0:
        limitations.append(
            f"{unverified_count} component source reference(s) could not be verified against the indexed file tree."
        )

    return artifact.model_copy(
        update={
            "components": validated_components,
            "source_references": list(seen_all.values()),
            "limitations": limitations,
        }
    )


class ArchitectureService:
    """Fetches, validates, imports, and persists repository architecture artifacts."""

    def __init__(
        self,
        settings: Settings,
        database: RepositoryDatabase,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._settings = settings
        self._database = database
        self._transport = transport

    async def fetch_and_store(
        self,
        owner: str,
        repo: str,
        *,
        provider_override: str | None = None,
        force_refresh: bool = False,
        commit_sha: str | None = None,
    ) -> ArchitectureArtifact:
        profile = (self._database.get_profile_by_commit(owner, repo, commit_sha)
                   if commit_sha else self._database.get_latest_profile(owner, repo))
        if profile is None:
            raise LookupError(f"Repository '{owner}/{repo}' must be indexed before fetching architecture.")

        if not force_refresh:
            existing = self._database.get_latest_architecture(owner, repo, profile.commit_sha)
            if diagram_ready(existing):
                return existing

        client = GitDiagramClient(
            self._settings,
            transport=self._transport,
            mode=provider_override,
        )
        artifact = await client.fetch_architecture(profile.identity, profile.commit_sha)
        artifact = validate_source_references(artifact, profile)

        # Preserve provenance: don't replace a verified artifact with an unverified one silently.
        existing = self._database.get_latest_architecture(owner, repo, profile.commit_sha)
        if (
            existing is not None
            and existing.version_status == VersionVerificationStatus.VERIFIED_MATCH
            and artifact.version_status != VersionVerificationStatus.VERIFIED_MATCH
        ):
            artifact.limitations.append(
                f"A previously verified artifact ({existing.artifact_id}) is preserved in storage."
            )
            self._database.save_architecture(artifact, make_active=False)
            return artifact

        self._database.save_architecture(artifact, make_active=True)
        return artifact

    def import_manual(
        self,
        owner: str,
        repo: str,
        payload: ManualArchitectureImportRequest,
    ) -> ArchitectureArtifact:
        profile = self._database.get_latest_profile(owner, repo)
        if profile is None:
            raise LookupError(f"Repository '{owner}/{repo}' must be indexed before importing architecture.")

        artifact = build_manual_artifact(profile.identity, profile.commit_sha, payload)
        artifact = validate_source_references(artifact, profile)
        self._database.save_architecture(artifact, make_active=True)
        return artifact

    def get_architecture(self, owner: str, repo: str) -> ArchitectureArtifact | None:
        profile = self._database.get_latest_profile(owner, repo)
        commit_sha = profile.commit_sha if profile is not None else None
        return self._database.get_latest_architecture(owner, repo, commit_sha)
