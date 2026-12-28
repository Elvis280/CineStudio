"""Bounded context builder and normalized evidence registry construction."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

from backend.config import Settings
from backend.graph.queries import get_component_detail, get_component_subgraph, list_components
from backend.intelligence.repository_classifier import classify_repository
from backend.intelligence.source_retriever import RetrievedSourceFile, SourceRetriever
from backend.models.architecture import (
    ArchitectureArtifact,
    ArchitectureProviderStatus,
    VersionVerificationStatus,
)
from backend.models.evidence import (
    EvidenceKind,
    EvidenceRecord,
    EvidenceRegistry,
    compute_excerpt_hash,
    make_evidence_id,
)
from backend.models.generation import GenerationMode, RepositoryClassification
from backend.models.knowledge_graph import KnowledgeGraph, NodeType
from backend.models.repository import RepositoryProfile, TechnologyContext


@dataclass
class GenerationContext:
    """Bounded, grounded payload handed to planning, scriptwriting, and visual direction."""

    mode: GenerationMode
    classification: RepositoryClassification
    evidence_registry: EvidenceRegistry
    context_fingerprint: str
    architecture_fingerprint: str | None
    payload: dict[str, Any]
    source_files: list[RetrievedSourceFile] = field(default_factory=list)
    bytes_fetched: int = 0
    limitations: list[str] = field(default_factory=list)
    unresolved_questions: list[str] = field(default_factory=list)
    partial: bool = False


class ContextBuilder:
    """Builds bounded OVERVIEW or COMPONENT_DEEP_DIVE generation contexts."""

    def __init__(self, settings: Settings, source_retriever: SourceRetriever) -> None:
        self._settings = settings
        self._retriever = source_retriever

    async def build(
        self,
        profile: RepositoryProfile,
        knowledge_graph: KnowledgeGraph,
        architecture: ArchitectureArtifact | None,
        *,
        mode: GenerationMode,
        component_id: str | None = None,
        fetch_source: bool = True,
    ) -> GenerationContext:
        classification = classify_repository(profile)
        registry = EvidenceRegistry(identity=profile.identity, commit_sha=profile.commit_sha)
        limitations = list(profile.limitations) + list(knowledge_graph.limitations)
        unresolved_questions: list[str] = []

        def add_evidence(
            kind: EvidenceKind,
            key: str,
            summary: str,
            *,
            provider_provenance: str,
            source_path: str | None = None,
            line_start: int | None = None,
            line_end: int | None = None,
            excerpt: str | None = None,
            version_status: VersionVerificationStatus = VersionVerificationStatus.VERIFIED_MATCH,
            validated_against_index: bool = True,
        ) -> str:
            eid = make_evidence_id(kind, key, profile.commit_sha)
            if not registry.has_id(eid):
                registry.records.append(
                    EvidenceRecord(
                        evidence_id=eid,
                        identity=profile.identity,
                        commit_sha=profile.commit_sha,
                        source_path=source_path,
                        line_start=line_start,
                        line_end=line_end,
                        excerpt=excerpt,
                        excerpt_hash=compute_excerpt_hash(excerpt),
                        classification=kind,
                        provider_provenance=provider_provenance,
                        version_status=version_status,
                        validated_against_index=validated_against_index,
                        summary=summary,
                    )
                )
            return eid

        # Base repository metadata evidence
        if profile.description:
            add_evidence(
                EvidenceKind.DOCUMENTATION_STATEMENT,
                "repo:description",
                f"Repository description: {profile.description}",
                provider_provenance="github_api",
                excerpt=profile.description[:400],
            )
        if profile.readme:
            add_evidence(
                EvidenceKind.DOCUMENTATION_STATEMENT,
                profile.readme_path or "README.md",
                f"README excerpt from {profile.readme_path or 'README.md'}",
                provider_provenance="github_api",
                source_path=profile.readme_path or "README.md",
                excerpt=profile.readme[:1000],
            )

        # Core runtime technologies (explicitly exclude example/test/doc deps from "core")
        core_techs = [
            t for t in profile.technologies if t.context == TechnologyContext.CORE_RUNTIME
        ]
        for tech in core_techs[:15]:
            kind = (
                EvidenceKind.DIRECTLY_OBSERVED_SOURCE
                if tech.evidence_classification.value == "confirmed_usage"
                else EvidenceKind.DECLARED_DEPENDENCY
            )
            add_evidence(
                kind,
                f"tech:{tech.name}:{tech.source_file}",
                f"{tech.name} ({tech.category}, context={tech.context.value}): {tech.evidence}",
                provider_provenance="technology_detector",
                source_path=None if tech.source_file.startswith("github:") else tech.source_file,
                validated_against_index=not tech.source_file.startswith("github:"),
            )

        # Architecture provenance & components
        arch_available = (
            architecture is not None
            and architecture.provider_status
            in {ArchitectureProviderStatus.AVAILABLE, ArchitectureProviderStatus.MANUAL_IMPORT}
        )
        arch_fingerprint: str | None = None
        if architecture is not None and arch_available:
            arch_fingerprint = hashlib.sha1(
                f"{architecture.artifact_id}|{architecture.version_status.value}".encode("utf-8")
            ).hexdigest()[:16]
            arch_kind = (
                EvidenceKind.USER_IMPORTED_ARCHITECTURE
                if architecture.provider_status == ArchitectureProviderStatus.MANUAL_IMPORT
                else EvidenceKind.GITDIAGRAM_INFERRED
            )
            if architecture.version_status == VersionVerificationStatus.UNKNOWN:
                unresolved_questions.append(
                    "The hosted GitDiagram artifact does not report a commit SHA; "
                    "verify whether its components match the indexed commit."
                )
            elif architecture.version_status == VersionVerificationStatus.MISMATCH:
                unresolved_questions.append(
                    f"Architecture artifact commit ({architecture.provider_commit_sha}) differs "
                    f"from indexed commit ({profile.commit_sha})."
                )
            for comp in architecture.components[:25]:
                add_evidence(
                    arch_kind,
                    f"comp:{comp.id}",
                    f"Component '{comp.name}' (group={comp.group or 'default'})",
                    provider_provenance=architecture.provider_name,
                    version_status=architecture.version_status,
                    validated_against_index=all(r.validated for r in comp.source_references) if comp.source_references else False,
                )

        # Mode-specific context selection
        selected_component_dict: dict[str, Any] | None = None
        components_payload: list[dict[str, Any]] = []
        source_candidates: list[str] = []

        if mode == GenerationMode.COMPONENT_DEEP_DIVE:
            if not component_id:
                raise ValueError("component_id is required for COMPONENT_DEEP_DIVE mode.")
            detail = get_component_detail(knowledge_graph, component_id)
            if detail is None:
                raise LookupError(f"Component '{component_id}' not found in knowledge graph.")

            selected_component_dict = {
                "id": detail.component.id,
                "name": detail.component.label,
                "group": detail.component.properties.get("group"),
                "description": detail.component.properties.get("description"),
                "source_files": detail.source_files,
                "unverified_references": detail.unverified_references,
            }
            if detail.unverified_references:
                unresolved_questions.append(
                    f"Unverified source path references for {detail.component.label}: "
                    f"{', '.join(detail.unverified_references)}"
                )
                add_evidence(
                    EvidenceKind.UNRESOLVED_CLAIM,
                    f"unverified:{detail.component.id}",
                    f"Unverified source references for {detail.component.label}: {detail.unverified_references}",
                    provider_provenance=architecture.provider_name if architecture else "unknown",
                    validated_against_index=False,
                )

            components_payload.append(selected_component_dict)
            subgraph = get_component_subgraph(
                knowledge_graph,
                component_id,
                depth=self._settings.max_subgraph_depth,
                max_nodes=80,
            )
            if subgraph is not None:
                for node in subgraph.nodes:
                    if node.node_type == NodeType.COMPONENT and node.id != detail.component.id:
                        components_payload.append(
                            {
                                "id": node.id,
                                "name": node.label,
                                "group": node.properties.get("group"),
                            }
                        )
            source_candidates = list(detail.source_files[: self._settings.max_source_files_per_generation])
        else:
            kg_components = list_components(knowledge_graph)
            for node in kg_components[:12]:
                components_payload.append(
                    {
                        "id": node.id,
                        "name": node.label,
                        "group": node.properties.get("group"),
                    }
                )
            # Entrypoints first, then manifests
            entrypoints = [f.path for f in profile.files if f.included and f.is_entrypoint]
            manifests = [f.path for f in profile.files if f.included and f.is_manifest]
            source_candidates = (entrypoints[:4] + manifests[:2])[: self._settings.max_source_files_per_generation]

        # Retrieve pinned source excerpts when requested
        retrieved_files: list[RetrievedSourceFile] = []
        bytes_fetched = 0
        if fetch_source and source_candidates:
            retrieval = await self._retriever.retrieve_files(profile, source_candidates)
            retrieved_files = retrieval.files
            bytes_fetched = retrieval.bytes_fetched
            limitations.extend(retrieval.limitations)
            for sf in retrieved_files:
                add_evidence(
                    EvidenceKind.DIRECTLY_OBSERVED_SOURCE,
                    f"source:{sf.path}",
                    f"Source excerpt from {sf.path} (lines {sf.line_start}-{sf.line_end})",
                    provider_provenance="github_api",
                    source_path=sf.path,
                    line_start=sf.line_start,
                    line_end=sf.line_end,
                    excerpt=sf.content[:1200],
                    version_status=VersionVerificationStatus.VERIFIED_MATCH,
                    validated_against_index=True,
                )

        # Build bounded payload respecting max_context_tokens (~4 chars per token)
        max_chars = self._settings.max_context_tokens * 4
        payload: dict[str, Any] = {
            "mode": mode.value,
            "repository": profile.identity.full_name,
            "commit_sha": profile.commit_sha,
            "description": profile.description,
            "repository_category": classification.category.value,
            "has_deployed_app_evidence": classification.has_deployed_app_evidence,
            "readme_excerpt": (profile.readme or "")[:2000],
            "core_technologies": [
                {"name": t.name, "category": t.category, "version": t.version, "source_file": t.source_file}
                for t in core_techs[:15]
            ],
            "architecture_available": arch_available,
            "architecture_version_status": (
                architecture.version_status.value if architecture else "unknown"
            ),
            "components": components_payload,
            "selected_component": selected_component_dict,
            "source_files": [
                {"path": sf.path, "line_start": sf.line_start, "line_end": sf.line_end, "excerpt": sf.content[:800]}
                for sf in retrieved_files
            ],
            "evidence_ids": [r.evidence_id for r in registry.records],
            "limitations": list(dict.fromkeys(limitations))[:15],
            "unresolved_questions": unresolved_questions[:10],
        }

        partial = False
        encoded = json.dumps(payload, ensure_ascii=False)
        if len(encoded) > max_chars:
            partial = True
            payload["readme_excerpt"] = payload["readme_excerpt"][:500]
            payload["source_files"] = payload["source_files"][:3]
            limitations.append(
                f"Generation context trimmed to fit MAX_CONTEXT_TOKENS={self._settings.max_context_tokens}."
            )

        fingerprint_source = json.dumps(
            {
                "repo": profile.identity.full_name,
                "commit_sha": profile.commit_sha,
                "mode": mode.value,
                "component_id": component_id,
                "arch_fingerprint": arch_fingerprint,
                "evidence_ids": sorted(registry.all_ids()),
            },
            sort_keys=True,
        )
        context_fingerprint = hashlib.sha1(fingerprint_source.encode("utf-8")).hexdigest()[:16]

        return GenerationContext(
            mode=mode,
            classification=classification,
            evidence_registry=registry,
            context_fingerprint=context_fingerprint,
            architecture_fingerprint=arch_fingerprint,
            payload=payload,
            source_files=retrieved_files,
            bytes_fetched=bytes_fetched,
            limitations=list(dict.fromkeys(limitations)),
            unresolved_questions=unresolved_questions,
            partial=partial,
        )
