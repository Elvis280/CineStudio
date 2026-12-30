"""Typed Pydantic schemas for Milestone 9: End-to-End Video Generation Jobs & Orchestration."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, model_validator
from backend.models.narration import NarrationLanguage, DEFAULT_ENGLISH_VOICE, resolve_voice


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class JobStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    COMPLETED_WITH_WARNINGS = "completed_with_warnings"
    FAILED = "failed"
    CANCELLED = "cancelled"


class StageName(str, Enum):
    REPOSITORY_INGESTION = "repository_ingestion"
    REPOSITORY_INTELLIGENCE = "repository_intelligence"
    EVIDENCE_RETRIEVAL = "evidence_retrieval"
    EDUCATIONAL_PLANNING = "educational_planning"
    CHAPTER_GENERATION = "chapter_generation"
    QUALITY_EVALUATION = "quality_evaluation"
    AUDIO_SYNTHESIS = "audio_synthesis"
    TIMELINE_COMPILATION = "timeline_compilation"
    COMPOSITION_GENERATION = "composition_generation"
    HYPERFRAMES_RENDERING = "hyperframes_rendering"
    FINAL_VERIFICATION = "final_verification"


STAGE_ORDER: tuple[StageName, ...] = (
    StageName.REPOSITORY_INGESTION,
    StageName.REPOSITORY_INTELLIGENCE,
    StageName.EVIDENCE_RETRIEVAL,
    StageName.EDUCATIONAL_PLANNING,
    StageName.CHAPTER_GENERATION,
    StageName.QUALITY_EVALUATION,
    StageName.AUDIO_SYNTHESIS,
    StageName.TIMELINE_COMPILATION,
    StageName.COMPOSITION_GENERATION,
    StageName.HYPERFRAMES_RENDERING,
    StageName.FINAL_VERIFICATION,
)


class StageStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    COMPLETED_WITH_WARNINGS = "completed_with_warnings"
    SKIPPED = "skipped"
    FAILED = "failed"
    CANCELLED = "cancelled"


class GenerationError(BaseModel):
    stage: str
    error_type: str
    message: str
    retryable: bool = False
    hint: str | None = None
    occurred_at: datetime = Field(default_factory=_utc_now)


class VideoGenerationRequest(BaseModel):
    repository_url: str
    video_type: str = "overview"  # historical metadata accepted only for reading
    commit_sha: str | None = None
    character_style: str = "stickman"  # single procedural presenter
    narration_language: NarrationLanguage = "english"
    voice: str = DEFAULT_ENGLISH_VOICE
    force_refresh: bool = False
    review_diagram: bool = False

    @model_validator(mode="after")
    def voice_matches_language(self):
        self.voice = resolve_voice(self.narration_language, self.voice if "voice" in self.model_fields_set else None)
        return self


class StageExecutionResult(BaseModel):
    job_id: str
    stage: StageName
    status: StageStatus = StageStatus.PENDING
    attempt_count: int = 0
    started_at: datetime | None = None
    completed_at: datetime | None = None
    input_refs: list[str] = Field(default_factory=list)
    output_refs: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None
    metrics: dict[str, Any] = Field(default_factory=dict)


class VideoArtifact(BaseModel):
    name: str
    kind: str  # mp4 | srt | vtt | json | markdown | png | html
    relative_path: str
    size_bytes: int = 0
    metadata: dict[str, Any] = Field(default_factory=dict)


class VideoGenerationJob(BaseModel):
    job_id: str
    repository_url: str
    owner: str = ""
    repo: str = ""
    commit_sha: str | None = None
    video_type: str = "overview"
    component_id: str | None = None
    component_name: str | None = None
    parent_job_id: str | None = None
    generation_fingerprint: str | None = None
    credential_mode: str = "server"  # server | byok; no secrets persisted
    character_style: str = "stickman"
    narration_language: NarrationLanguage = "english"
    voice: str = DEFAULT_ENGLISH_VOICE
    strict_quality: bool = False
    diagram_preview_approved: bool = False
    status: JobStatus = JobStatus.QUEUED
    current_stage: StageName | None = None
    output_dir: str = ""
    warnings: list[str] = Field(default_factory=list)
    error: GenerationError | None = None
    locked_by: str | None = None
    created_at: datetime = Field(default_factory=_utc_now)
    updated_at: datetime = Field(default_factory=_utc_now)
    completed_at: datetime | None = None
    request: VideoGenerationRequest


class RenderProgress(BaseModel):
    phase: str
    percent: float
    frames_done: int | None = None
    frames_total: int | None = None
    estimated_capture_seconds_remaining: int | None = None


class VideoGenerationProgress(BaseModel):
    job_id: str
    status: JobStatus
    current_stage: StageName | None
    completed_stages: int
    total_stages: int
    percent_complete: float
    active_stage_elapsed_seconds: float | None = None
    render_progress: RenderProgress | None = None
    diagram_url: str | None = None
    diagram_preview_url: str | None = None
    stages: list[StageExecutionResult] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    error: GenerationError | None = None


class GenerationManifest(BaseModel):
    job_id: str
    repository_url: str
    owner: str
    repo: str
    commit_sha: str
    video_type: str = "overview"
    component_id: str | None = None
    component_name: str | None = None
    parent_job_id: str | None = None
    generation_fingerprint: str | None = None
    character_style: str
    voice: str
    narration_language: NarrationLanguage = "english"
    status: JobStatus
    provider_used: str = ""
    model_used: str = ""
    is_mock: bool = False
    architecture_version_status: str = "unknown"
    deployment_version_status: str = "unknown"
    chapter_count: int = 0
    scene_count: int = 0
    narration_word_count: int = 0
    audio_duration_seconds: float = 0.0
    video_duration_seconds: float = 0.0
    video_size_bytes: int = 0
    video_resolution: str = "1920x1080"
    video_fps: str = "30/1"
    audio_sample_rate: str = "48000"
    pipeline_wall_seconds: float = 0.0
    render_seconds: float = 0.0
    token_usage: dict[str, Any] = Field(default_factory=dict)
    quality_summary: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    artifacts: list[VideoArtifact] = Field(default_factory=list)
    stage_timings: dict[str, float] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=_utc_now)
