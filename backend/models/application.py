"""Typed Pydantic schemas for Milestone 7: Application Discovery & Secure Screenshot Capture."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field

from backend.models.repository import RepositoryIdentity


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class CandidateClassification(str, Enum):
    LIVE_APPLICATION = "live_application"
    INTERACTIVE_PLAYGROUND = "interactive_playground"
    DOCUMENTATION = "documentation"
    MARKETING_LANDING = "marketing_landing"
    REPOSITORY_PAGE = "repository_page"
    API_ENDPOINT = "api_endpoint"
    STATIC_SCREENSHOT = "static_screenshot"
    DOWNLOAD_LINK = "download_link"
    UNRELATED_WEBSITE = "unrelated_website"


class CaptureStatus(str, Enum):
    PENDING = "pending"
    COMPLETE = "complete"
    PARTIAL = "partial"
    SKIPPED = "skipped"
    BLOCKED = "blocked"
    FAILED = "failed"


class QualityClassification(str, Enum):
    USABLE = "usable"
    BLANK_PAGE = "blank_page"
    LOADING_SCREEN = "loading_screen"
    ERROR_PAGE = "error_page"
    LOGIN_WALL = "login_wall"
    CAPTCHA_SCREEN = "captcha_screen"
    CONSENT_OVERLAY = "consent_overlay"
    BROKEN_LAYOUT = "broken_layout"
    UNAVAILABLE_DEPLOYMENT = "unavailable_deployment"
    NON_APPLICATION = "non_application"


class DeploymentVersionStatus(str, Enum):
    UNKNOWN = "unknown"
    VERIFIED = "verified"
    MISMATCHED = "mismatched"


class ApplicationCandidate(BaseModel):
    candidate_id: str
    url: str
    normalized_url: str
    classification: CandidateClassification
    source: str  # github_homepage | readme_link | github_pages | user_supplied
    anchor_text: str = ""
    evidence_excerpt: str = ""
    rank_score: float = 0.0
    is_allowed: bool = True
    rejection_reason: str | None = None


class ApplicationDiscoveryResult(BaseModel):
    identity: RepositoryIdentity
    commit_sha: str
    candidates: list[ApplicationCandidate] = Field(default_factory=list)
    rejected_count: int = 0
    best_application_url: str | None = None
    notes: list[str] = Field(default_factory=list)
    discovered_at: datetime = Field(default_factory=_utc_now)


class ScreenshotRegion(BaseModel):
    region_id: str
    kind: str  # heading | button | nav | main | input | section
    label: str
    x: float
    y: float
    width: float
    height: float
    # Normalized 0..1 coordinates relative to final screenshot pixels
    norm_x: float = 0.0
    norm_y: float = 0.0
    norm_width: float = 0.0
    norm_height: float = 0.0


class CaptureRequest(BaseModel):
    urls: list[str] | None = None
    viewport_width: int = Field(default=1280, ge=320, le=3840)
    viewport_height: int = Field(default=720, ge=240, le=2160)
    device_scale_factor: float = Field(default=1.0, ge=1.0, le=2.0)
    full_page: bool = False
    max_pages: int = Field(default=3, ge=1, le=10)
    force_refresh: bool = False


class ScreenshotArtifact(BaseModel):
    artifact_id: str
    identity: RepositoryIdentity
    commit_sha: str
    cache_key: str
    original_url: str
    final_url: str | None = None
    discovery_source: str = "discovered"
    page_classification: CandidateClassification = CandidateClassification.LIVE_APPLICATION
    capture_status: CaptureStatus = CaptureStatus.PENDING
    quality_classification: QualityClassification = QualityClassification.USABLE
    deployment_version_status: DeploymentVersionStatus = DeploymentVersionStatus.UNKNOWN
    is_live_capture: bool = True
    is_fixture: bool = False
    screenshot_path: str | None = None
    width_px: int = 0
    height_px: int = 0
    viewport_width: int = 1280
    viewport_height: int = 720
    device_scale_factor: float = 1.0
    page_title: str = ""
    visible_headings: list[str] = Field(default_factory=list)
    visible_nav_labels: list[str] = Field(default_factory=list)
    visible_button_labels: list[str] = Field(default_factory=list)
    visible_input_labels: list[str] = Field(default_factory=list)
    regions: list[ScreenshotRegion] = Field(default_factory=list)
    blocked_subresources: int = 0
    warnings: list[str] = Field(default_factory=list)
    error_reason: str | None = None
    captured_at: datetime = Field(default_factory=_utc_now)
    metadata: dict[str, Any] = Field(default_factory=dict)


class CaptureResult(BaseModel):
    identity: RepositoryIdentity
    commit_sha: str
    status: CaptureStatus
    artifacts: list[ScreenshotArtifact] = Field(default_factory=list)
    skipped_count: int = 0
    blocked_count: int = 0
    failed_count: int = 0
    cache_hits: int = 0
    warnings: list[str] = Field(default_factory=list)
