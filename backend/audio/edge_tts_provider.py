"""Async Edge TTS adapter using edge-tts WordBoundary metadata."""

from __future__ import annotations

import asyncio
from typing import Any

from backend.audio.provider import AudioProvider, SynthesisResult, TTSProviderError
from backend.models.audio import TimingProvenance, VoiceConfig, WordTiming

# Edge TTS returns offsets and durations in 100-nanosecond ticks (1e7 ticks = 1.0 s).
_TICKS_PER_SECOND = 10_000_000.0


class EdgeTTSProvider(AudioProvider):
    """Online Edge TTS synthesis provider with bounded retries and word boundaries."""

    name = "edge_tts"

    def __init__(self, *, max_retries: int = 2, retry_delay_seconds: float = 2.0) -> None:
        self.max_retries = max(0, max_retries)
        self.retry_delay_seconds = max(0.1, retry_delay_seconds)

    async def list_voices(self) -> list[dict[str, Any]]:
        try:
            import edge_tts
        except ImportError as exc:
            raise TTSProviderError(
                "edge-tts package is not installed.", category="missing_dependency", retryable=False
            ) from exc

        try:
            voices = await edge_tts.list_voices()
            return list(voices)
        except Exception as exc:
            raise TTSProviderError(
                f"Failed to list Edge TTS voices: {exc}", category="network_error", retryable=True
            ) from exc

    async def synthesize(
        self,
        text: str,
        voice_config: VoiceConfig,
        *,
        timeout_seconds: float = 45.0,
    ) -> SynthesisResult:
        if not text or not text.strip():
            raise TTSProviderError("Cannot synthesize empty narration text.", category="invalid_input")

        try:
            import edge_tts
        except ImportError as exc:
            raise TTSProviderError(
                "edge-tts package is not installed.", category="missing_dependency", retryable=False
            ) from exc

        # A long scene needs more time, but a silent socket must not block the
        # entire video. Only this adapter retries; avoid nested library retries.
        total_timeout = max(timeout_seconds, min(120.0, 25.0 + len(text) * 0.08))
        attempts = self.max_retries + 1
        failure = TTSProviderError("Edge TTS did not complete.", category="edge_network", retryable=True)

        for attempt in range(attempts):
            try:
                return await asyncio.wait_for(
                    self._stream_once(edge_tts, text, voice_config, total_timeout),
                    timeout=total_timeout,
                )
            except asyncio.TimeoutError:
                failure = TTSProviderError("Edge narration request timed out.", category="edge_timeout", retryable=True)
            except TTSProviderError as exc:
                failure = exc
            except Exception as exc:
                # Do not persist upstream exception strings (they may include URLs).
                status = getattr(exc, "status", None)
                if status == 429:
                    failure = TTSProviderError("Edge TTS is temporarily rate limited.", category="quota_exhausted", retryable=True)
                    break
                if status in (401, 403):
                    failure = TTSProviderError("Edge TTS refused the request.", category="edge_access_denied", retryable=True)
                    break
                if type(exc).__name__ in {"NoAudioReceived", "ConnectionClosedBeforeAudio", "IncompleteAudio"}:
                    failure = TTSProviderError("The selected Edge voice did not return complete audio.", category="edge_voice_unavailable", retryable=True)
                else:
                    failure = TTSProviderError("Edge TTS connection failed.", category="edge_network", retryable=True)
            if not failure.retryable:
                break
            if attempt < attempts - 1:
                await asyncio.sleep(self.retry_delay_seconds * (2 ** attempt))

        raise failure

    async def _stream_once(
        self,
        edge_tts: Any,
        text: str,
        voice_config: VoiceConfig,
        timeout_seconds: float,
    ) -> SynthesisResult:
        communicate = edge_tts.Communicate(
            text=text,
            voice=voice_config.voice,
            rate=voice_config.rate,
            pitch=voice_config.pitch,
            volume=voice_config.volume,
            boundary="WordBoundary",
            receive_timeout=max(10, min(30, int(timeout_seconds))),
            max_retries=0,
        )
        audio_chunks: list[bytes] = []
        word_timings: list[WordTiming] = []
        warnings: list[str] = []

        async for chunk in communicate.stream():
            ctype = chunk.get("type")
            if ctype == "audio":
                data = chunk.get("data")
                if data:
                    audio_chunks.append(data)
            elif ctype == "WordBoundary":
                raw_text = str(chunk.get("text", "")).strip()
                if not raw_text:
                    continue
                offset = float(chunk.get("offset", 0)) / _TICKS_PER_SECOND
                dur = max(0.0, float(chunk.get("duration", 0)) / _TICKS_PER_SECOND)
                word_timings.append(
                    WordTiming(
                        word=raw_text,
                        start_seconds=round(offset, 4),
                        end_seconds=round(offset + dur, 4),
                        duration_seconds=round(dur, 4),
                        provenance=TimingProvenance.EDGE_TTS_WORD_BOUNDARY,
                    )
                )

        audio_bytes = b"".join(audio_chunks)
        if not audio_bytes:
            raise TTSProviderError(
                f"Edge TTS returned empty audio for voice '{voice_config.voice}'.",
                category="edge_voice_unavailable",
                retryable=True,
            )

        provenance = (
            TimingProvenance.EDGE_TTS_WORD_BOUNDARY
            if word_timings
            else TimingProvenance.NONE
        )
        if not word_timings:
            raise TTSProviderError("Edge TTS did not return word timing metadata.", category="edge_alignment", retryable=True)

        return SynthesisResult(
            audio_bytes=audio_bytes,
            audio_format="mp3",
            word_timings=word_timings,
            timing_provenance=provenance,
            warnings=warnings,
            metadata={"voice": voice_config.voice, "rate": voice_config.rate},
        )
