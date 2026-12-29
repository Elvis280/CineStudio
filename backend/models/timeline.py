"""Typed Pydantic schemas for synchronized scene, chapter, and video timelines."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, Field

from backend.models.audio import (
    AudioStatus,
    MouthEvent,
    SubtitleSegment,
    TimingProvenance,
    VoiceConfig,
    WordTiming,
)
from backend.models.storyboard import AnimationAction, CharacterInstruction, SceneTemplate, VisualElement


class ResolvedAnimationCue(BaseModel):
    """Storyboard animation cue resolved to an exact deterministic timestamp."""

    cue_id: str
    action: AnimationAction
    target_id: str
    trigger_phrase: str | None = None
    occurrence_index: int = 0
    scene_event: str | None = None
    resolved_time_seconds: float | None = Field(default=None, ge=0.0)
    duration_seconds: float = Field(default=0.5, ge=0.0)
    resolution_method: str  # phrase_match | spoken_phrase_match | scene_event | unresolved
    matched_text: str | None = None
    warning: str | None = None


class SceneTimeline(BaseModel):
    """Fully resolved, adaptive-duration timeline for a single scene."""

    scene_id: str
    chapter_id: str
    template: SceneTemplate
    title: str
    video_start_seconds: float = Field(..., ge=0.0)
    video_end_seconds: float = Field(..., ge=0.0)
    duration_seconds: float = Field(..., ge=0.0)
    intro_padding_seconds: float = Field(default=0.45, ge=0.0)
    outro_padding_seconds: float = Field(default=0.65, ge=0.0)
    visual_hold_seconds: float = Field(default=0.0, ge=0.0)
    audio_artifact_id: str | None = None
    audio_path: str | None = None
    audio_offset_seconds: float = Field(default=0.45, ge=0.0)
    audio_duration_seconds: float = Field(default=0.0, ge=0.0)
    timing_provenance: TimingProvenance = TimingProvenance.NONE
    original_narration: str = ""
    spoken_narration: str = ""
    character: CharacterInstruction = Field(default_factory=CharacterInstruction)
    visual_elements: list[VisualElement] = Field(default_factory=list)
    word_timings: list[WordTiming] = Field(default_factory=list)
    subtitles: list[SubtitleSegment] = Field(default_factory=list)
    mouth_events: list[MouthEvent] = Field(default_factory=list)
    animation_cues: list[ResolvedAnimationCue] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class ChapterTimeline(BaseModel):
    """Cumulative chapter span compiled from resolved scene timelines."""

    chapter_id: str
    order: int
    title: str
    video_start_seconds: float = Field(..., ge=0.0)
    video_end_seconds: float = Field(..., ge=0.0)
    duration_seconds: float = Field(..., ge=0.0)
    scene_ids: list[str] = Field(default_factory=list)


class VideoTimeline(BaseModel):
    """Complete compiled adaptive video timeline ready for HyperFrames rendering."""

    storyboard_id: str
    commit_sha: str | None = None
    title: str
    status: AudioStatus = AudioStatus.COMPLETE
    voice_config: VoiceConfig
    total_duration_seconds: float = Field(..., ge=0.0)
    chapters: list[ChapterTimeline] = Field(default_factory=list)
    scenes: list[SceneTimeline] = Field(default_factory=list)
    subtitles: list[SubtitleSegment] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class AudioSynthesisRequest(BaseModel):
    """API request payload for synthesizing narration for a storyboard."""

    voice: str | None = None
    rate: str | None = None
    pitch: str | None = None
    volume: str | None = None
    intro_padding_seconds: float | None = Field(default=None, ge=0.0, le=10.0)
    outro_padding_seconds: float | None = Field(default=None, ge=0.0, le=10.0)
    retry_failed_only: bool = True
    force_refresh: bool = False
