"""Abstract audio synthesis and optional alignment (Whisper fallback) interfaces."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from backend.models.audio import TimingProvenance, VoiceConfig, WordTiming


class TTSProviderError(RuntimeError):
    """Raised when a TTS provider fails to synthesize audio."""

    def __init__(self, message: str, *, category: str = "provider_error", retryable: bool = False) -> None:
        super().__init__(message)
        self.category = category
        self.retryable = retryable


@dataclass
class SynthesisResult:
    """Raw output returned by an AudioProvider for one narration segment."""

    audio_bytes: bytes
    audio_format: str = "mp3"
    word_timings: list[WordTiming] = field(default_factory=list)
    timing_provenance: TimingProvenance = TimingProvenance.NONE
    warnings: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


class AudioProvider(ABC):
    """Abstract async interface for text-to-speech providers."""

    name: str = "abstract"

    @abstractmethod
    async def synthesize(
        self,
        text: str,
        voice_config: VoiceConfig,
        *,
        timeout_seconds: float = 45.0,
    ) -> SynthesisResult:
        """Synthesize spoken text into audio bytes + optional word-boundary metadata."""

    async def list_voices(self) -> list[dict[str, Any]]:
        """Discover available voices dynamically when supported."""
        return []


class AlignmentProvider(ABC):
    """Optional interface for future forced-alignment backends (e.g., Whisper)."""

    name: str = "abstract_alignment"

    @abstractmethod
    async def align(
        self,
        audio_path: Path,
        transcript: str,
    ) -> list[WordTiming]:
        """Align a transcript against an existing audio file to produce word timings."""
