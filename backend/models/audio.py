"""Typed Pydantic schemas for audio synthesis, word timings, subtitles, and mouth events."""

from __future__ import annotations

from enum import Enum

from backend.models.narration import DEFAULT_ENGLISH_VOICE
from pydantic import BaseModel, Field


class TimingProvenance(str, Enum):
    """Source of word-boundary timestamps."""

    EDGE_TTS_WORD_BOUNDARY = "edge_tts_word_boundary"
    WHISPER_ALIGNED = "whisper_aligned"
    ESTIMATED_FALLBACK = "estimated_fallback"
    NONE = "none"


class VoiceConfig(BaseModel):
    """Voice synthesis parameters for a TTS request."""

    provider: str = "edge_tts"
    voice: str = DEFAULT_ENGLISH_VOICE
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
