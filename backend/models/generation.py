"""Schemas for generation requests, classification, validation, and persistence."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field

from backend.intelligence.usage_tracker import TokenUsageSummary
from backend.models.evidence import EvidenceRegistry
from backend.models.repository import RepositoryIdentity
from backend.models.storyboard import ChapterPlan, VideoStoryboard


class GenerationMode(str, Enum):
    """Supported storyboard generation modes."""

    OVERVIEW = "OVERVIEW"
    COMPONENT_DEEP_DIVE = "COMPONENT_DEEP_DIVE"


class GenerationStatus(str, Enum):
    """Lifecycle status of a storyboard generation run."""

    PENDING = "pending"
    COMPLETE = "complete"
    PARTIAL = "partial"
    FAILED = "failed"
    VALIDATION_FAILED = "validation_failed"


class RepositoryCategory(str, Enum):
    """Evidence-backed classification of a repository's primary software type."""

    WEB_APPLICATION = "web_application"
    MOBILE_APPLICATION = "mobile_application"
    API_SERVICE = "api_service"
    CLI_TOOL = "cli_tool"
    LIBRARY_OR_FRAMEWORK = "library_or_framework"
    MACHINE_LEARNING_PROJECT = "machine_learning_project"
    DEVELOPER_TOOLING = "developer_tooling"
    INFRASTRUCTURE = "infrastructure"
    OTHER_OR_UNKNOWN = "other_or_unknown"


class RepositoryClassification(BaseModel):
    """Result of deterministic repository classification with supporting reasons."""

    category: RepositoryCategory
    confidence: float = Field(..., ge=0.0, le=1.0)
    has_deployed_app_evidence: bool = False
    reasons: list[str] = Field(default_factory=list)


class GenerationRequest(BaseModel):
    """API request payload for POST /api/repositories/{owner}/{repo}/storyboards."""

    mode: GenerationMode = GenerationMode.OVERVIEW
    component_id: str | None = Field(
        default=None,
        description="Required when mode is COMPONENT_DEEP_DIVE.",
    )
    force_refresh: bool = Field(
        default=False,
        description="Bypass generation cache and re-run storytelling pipeline.",
    )


class ValidationIssue(BaseModel):
    """Actionable storyboard validation or grounding review finding."""

    severity: str  # error | warning
    code: str
    message: str
    scene_id: str | None = None
    chapter_id: str | None = None


class ValidationReport(BaseModel):
    """Structural and evidence-oriented validation result."""

    is_valid: bool
    issues: list[ValidationIssue] = Field(default_factory=list)
    unresolved_factual_questions: list[str] = Field(default_factory=list)


class GenerationRecord(BaseModel):
    """Full persisted record of a storyboard generation run (never stores API keys)."""

    storyboard_id: str
    identity: RepositoryIdentity
    commit_sha: str
    mode: GenerationMode
    selected_component_id: str | None = None
    status: GenerationStatus
    provider_name: str
    model_name: str
    is_mock: bool = False
    prompt_version: str
    context_fingerprint: str
    architecture_artifact_id: str | None = None
    architecture_fingerprint: str | None = None
    repository_classification: RepositoryClassification | None = None
    chapter_plan: ChapterPlan | None = None
    evidence_registry: EvidenceRegistry | None = None
    storyboard: VideoStoryboard | None = None
    validation_report: ValidationReport | None = None
    llm_calls_used: int = 0
    source_files_fetched: int = 0
    bytes_fetched: int = 0
    limitations: list[str] = Field(default_factory=list)
    error_message: str | None = None
    from_cache: bool = False
    # Milestone 3.1: multi-provider routing, usage, and resume metadata
    provider_availability: dict[str, dict[str, Any]] = Field(default_factory=dict)
    task_routing: dict[str, dict[str, Any]] = Field(default_factory=dict)
    providers_used: list[dict[str, str]] = Field(default_factory=list)
    token_usage: TokenUsageSummary | None = None
    fallback_history: list[dict[str, Any]] = Field(default_factory=list)
    resumed_from_checkpoint: bool = False
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class GenerationSummary(BaseModel):
    """Lightweight summary returned by GET /api/repositories/{owner}/{repo}/storyboards."""

    storyboard_id: str
    mode: GenerationMode
    selected_component_id: str | None = None
    commit_sha: str
    status: GenerationStatus
    provider_name: str
    model_name: str
    is_mock: bool = False
    chapter_count: int = 0
    scene_count: int = 0
    created_at: datetime
