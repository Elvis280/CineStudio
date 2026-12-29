"""Typed Pydantic schemas for audio synthesis, word timings, subtitles, and mouth events."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class AudioStatus(str, Enum):
    """Lifecycle state of synthesized narration audio."""

    PENDING = "pending"
    COMPLETE = "complete"
    FAILED = "failed"
    PARTIAL = "partial"
    UNAVAILABLE = "unavailable"


class TimingProvenance(str, Enum):
    """Source of word-boundary timestamps."""

    EDGE_TTS_WORD_BOUNDARY = "edge_tts_word_boundary"
    WHISPER_ALIGNED = "whisper_aligned"
    ESTIMATED_FALLBACK = "estimated_fallback"
    NONE = "none"


class VoiceConfig(BaseModel):
    """Voice synthesis parameters for a TTS request."""

    provider: str = "edge_tts"
    voice: str = "en-AU-WilliamMultilingualNeural"
    rate: str = "+0%"
    pitch: str = "+0Hz"
    volume: str = "+0%"


class PronunciationMapping(BaseModel):
    """Mapping between an original narration term and its spoken TTS form."""

    original_term: str
    spoken_term: str
    original_start: int = Field(..., ge=0)
    original_end: int = Field(..., ge=0)
    spoken_start: int = Field(..., ge=0)
    spoken_end: int = Field(..., ge=0)


class WordTiming(BaseModel):
    """Single word boundary in seconds relative to audio start."""

    word: str
    start_seconds: float = Field(..., ge=0.0)
    end_seconds: float = Field(..., ge=0.0)
    duration_seconds: float = Field(..., ge=0.0)
    provenance: TimingProvenance = TimingProvenance.EDGE_TTS_WORD_BOUNDARY


class SpeechInterval(BaseModel):
    """Contiguous active speech region in seconds."""

    start_seconds: float = Field(..., ge=0.0)
    end_seconds: float = Field(..., ge=0.0)
    word_count: int = Field(default=0, ge=0)


class SubtitleSegment(BaseModel):
    """Readable phrase-level caption segment."""

    index: int = Field(..., ge=1)
    start_seconds: float = Field(..., ge=0.0)
    end_seconds: float = Field(..., ge=0.0)
    text: str
    word_indices: list[int] = Field(default_factory=list)


class MouthEvent(BaseModel):
    """Deterministic approximate mouth-shape event (not phoneme-accurate lip-sync)."""

    time_seconds: float = Field(..., ge=0.0)
    duration_seconds: float = Field(..., ge=0.0)
    state: str  # rest | closed | small_open | wide_open | rounded | puckered | teeth | tongue
    word: str | None = None
    method: str = "approximate_heuristic"


class AudioArtifact(BaseModel):
    """Complete synthesized narration artifact for a single scene."""

    artifact_id: str
    cache_key: str
    storyboard_id: str
    scene_id: str
    chapter_id: str | None = None
    commit_sha: str | None = None
    original_narration: str
    spoken_narration: str
    pronunciation_mappings: list[PronunciationMapping] = Field(default_factory=list)
    pronunciation_version: str = "1.0"
    voice_config: VoiceConfig
    audio_path: str | None = None
    audio_format: str = "mp3"
    measured_duration_seconds: float | None = Field(default=None, ge=0.0)
    duration_source: str = "ffprobe"
    word_timings: list[WordTiming] = Field(default_factory=list)
    speech_intervals: list[SpeechInterval] = Field(default_factory=list)
    subtitles: list[SubtitleSegment] = Field(default_factory=list)
    mouth_events: list[MouthEvent] = Field(default_factory=list)
    timing_provenance: TimingProvenance = TimingProvenance.NONE
    status: AudioStatus = AudioStatus.PENDING
    error_message: str | None = None
    warnings: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class NarrationAudio(BaseModel):
    """Aggregated audio synthesis result for an entire storyboard."""

    storyboard_id: str
    status: AudioStatus
    provider: str
    voice_config: VoiceConfig
    artifacts: list[AudioArtifact] = Field(default_factory=list)
    failed_scene_ids: list[str] = Field(default_factory=list)
    total_audio_duration_seconds: float = 0.0
    cache_hits: int = 0
    synthesized_count: int = 0
    warnings: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
