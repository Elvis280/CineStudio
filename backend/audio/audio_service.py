"""Audio synthesis orchestration with deterministic caching, FFprobe measurement, and retries."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from backend.audio.audio_processor import probe_audio_duration, safe_audio_path
from backend.audio.edge_tts_provider import EdgeTTSProvider
from backend.audio.pronunciation import PronunciationNormalizer
from backend.audio.provider import AudioProvider, TTSProviderError
from backend.audio.subtitles import build_subtitle_segments
from backend.audio.timing import build_speech_intervals, normalize_word_timings
from backend.audio.visemes import build_mouth_events
from backend.config import Settings
from backend.models.audio import (
    AudioArtifact,
    AudioStatus,
    NarrationAudio,
    TimingProvenance,
    VoiceConfig,
)
from backend.models.storyboard import VideoStoryboard
from backend.models.timeline import VideoTimeline
from backend.audio.synchronization import compile_video_timeline
from backend.storage.database import RepositoryDatabase


def compute_audio_cache_key(
    *,
    original_narration: str,
    spoken_narration: str,
    voice_config: VoiceConfig,
    pronunciation_version: str,
) -> str:
    """Build a stable SHA-256 fingerprint for an audio synthesis artifact."""
    payload = {
        "original": original_narration.strip(),
        "spoken": spoken_narration.strip(),
        "provider": voice_config.provider,
        "voice": voice_config.voice,
        "rate": voice_config.rate,
        "pitch": voice_config.pitch,
        "volume": voice_config.volume,
        "pronunciation_version": pronunciation_version,
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


class AudioService:
    """Coordinates TTS synthesis, FFprobe duration probing, caching, and timeline compilation."""

    def __init__(
        self,
        settings: Settings,
        database: RepositoryDatabase,
        *,
        provider: AudioProvider | None = None,
        pronunciation: PronunciationNormalizer | None = None,
    ) -> None:
        self.settings = settings
        self.database = database
        self.provider: AudioProvider = provider or EdgeTTSProvider(
            max_retries=settings.tts_max_retries,
        )
        self.pronunciation = pronunciation or PronunciationNormalizer()
        self.cache_dir: Path = settings.audio_cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    def default_voice_config(self) -> VoiceConfig:
        return VoiceConfig(
            provider=self.provider.name,
            voice=self.settings.tts_voice,
            rate=self.settings.tts_rate,
            pitch=self.settings.tts_pitch,
            volume=self.settings.tts_volume,
        )

    async def synthesize_storyboard(
        self,
        storyboard: VideoStoryboard,
        *,
        voice_config: VoiceConfig | None = None,
        intro_padding_seconds: float | None = None,
        outro_padding_seconds: float | None = None,
        retry_failed_only: bool = True,
        force_refresh: bool = False,
    ) -> tuple[NarrationAudio, VideoTimeline]:
        """Synthesize narration for every scene of a validated storyboard with cache reuse."""
        cfg = voice_config or self.default_voice_config()
        intro_pad = (
            self.settings.scene_intro_padding_seconds
            if intro_padding_seconds is None
            else intro_padding_seconds
        )
        outro_pad = (
            self.settings.scene_outro_padding_seconds
            if outro_padding_seconds is None
            else outro_padding_seconds
        )

        existing = self.database.get_audio_artifacts_for_storyboard(storyboard.storyboard_id)
        existing_by_scene = {a.scene_id: a for a in existing}

        artifacts: list[AudioArtifact] = []
        artifacts_by_scene: dict[str, AudioArtifact] = {}
        failed_scene_ids: list[str] = []
        warnings: list[str] = []
        cache_hits = 0
        synthesized_count = 0
        total_audio_dur = 0.0

        for chapter in sorted(storyboard.chapters, key=lambda c: c.order):
            for scene in chapter.scenes:
                orig_text = scene.full_narration_text.strip()
                norm = self.pronunciation.normalize(orig_text)
                cache_key = compute_audio_cache_key(
                    original_narration=orig_text,
                    spoken_narration=norm.spoken_text,
                    voice_config=cfg,
                    pronunciation_version=norm.dictionary_version,
                )
                artifact_id = f"aud:{storyboard.storyboard_id}:{scene.scene_id}:{cache_key[:10]}"

                # 1. Reuse existing successful scene artifact when allowed
                prev = existing_by_scene.get(scene.scene_id)
                if (
                    not force_refresh
                    and prev is not None
                    and prev.status == AudioStatus.COMPLETE
                    and prev.cache_key == cache_key
                    and prev.audio_path
                    and Path(prev.audio_path).exists()
                ):
                    artifacts.append(prev)
                    artifacts_by_scene[scene.scene_id] = prev
                    cache_hits += 1
                    total_audio_dur += prev.measured_duration_seconds or 0.0
                    continue

                if (
                    not force_refresh
                    and retry_failed_only
                    and prev is not None
                    and prev.status == AudioStatus.COMPLETE
                    and prev.audio_path
                    and Path(prev.audio_path).exists()
                ):
                    artifacts.append(prev)
                    artifacts_by_scene[scene.scene_id] = prev
                    cache_hits += 1
                    total_audio_dur += prev.measured_duration_seconds or 0.0
                    continue

                # 2. Check cross-storyboard cache by cache_key
                cached = None if force_refresh else self.database.get_audio_artifact_by_cache_key(cache_key)
                if (
                    cached is not None
                    and cached.status == AudioStatus.COMPLETE
                    and cached.audio_path
                    and Path(cached.audio_path).exists()
                ):
                    reused = cached.model_copy(
                        update={
                            "artifact_id": artifact_id,
                            "storyboard_id": storyboard.storyboard_id,
                            "scene_id": scene.scene_id,
                            "chapter_id": chapter.chapter_id,
                            "commit_sha": storyboard.commit_sha,
                        }
                    )
                    self.database.save_audio_artifact(reused)
                    artifacts.append(reused)
                    artifacts_by_scene[scene.scene_id] = reused
                    cache_hits += 1
                    total_audio_dur += reused.measured_duration_seconds or 0.0
                    continue

                # 3. Synthesize fresh audio for scene
                if not orig_text:
                    art = AudioArtifact(
                        artifact_id=artifact_id,
                        cache_key=cache_key,
                        storyboard_id=storyboard.storyboard_id,
                        scene_id=scene.scene_id,
                        chapter_id=chapter.chapter_id,
                        commit_sha=storyboard.commit_sha,
                        original_narration="",
                        spoken_narration="",
                        pronunciation_version=norm.dictionary_version,
                        voice_config=cfg,
                        measured_duration_seconds=0.0,
                        duration_source="none",
                        status=AudioStatus.COMPLETE,
                        warnings=["Scene has empty narration; zero-length audio placeholder recorded."],
                    )
                    self.database.save_audio_artifact(art)
                    artifacts.append(art)
                    artifacts_by_scene[scene.scene_id] = art
                    continue

                try:
                    result = await self.provider.synthesize(
                        norm.spoken_text,
                        cfg,
                        timeout_seconds=self.settings.tts_timeout_seconds,
                    )
                    out_path = safe_audio_path(self.cache_dir, cache_key, result.audio_format)
                    out_path.write_bytes(result.audio_bytes)

                    measured_dur = probe_audio_duration(out_path)
                    cleaned_words, norm_warnings = normalize_word_timings(
                        result.word_timings,
                        measured_duration_seconds=measured_dur,
                    )
                    intervals = build_speech_intervals(cleaned_words)
                    subtitles = build_subtitle_segments(cleaned_words)
                    mouth_events = build_mouth_events(
                        cleaned_words,
                        total_duration_seconds=measured_dur,
                    )
                    art_warnings = [*result.warnings, *norm_warnings]
                    art = AudioArtifact(
                        artifact_id=artifact_id,
                        cache_key=cache_key,
                        storyboard_id=storyboard.storyboard_id,
                        scene_id=scene.scene_id,
                        chapter_id=chapter.chapter_id,
                        commit_sha=storyboard.commit_sha,
                        original_narration=orig_text,
                        spoken_narration=norm.spoken_text,
                        pronunciation_mappings=norm.mappings,
                        pronunciation_version=norm.dictionary_version,
                        voice_config=cfg,
                        audio_path=str(out_path),
                        audio_format=result.audio_format,
                        measured_duration_seconds=measured_dur,
                        duration_source="ffprobe",
                        word_timings=cleaned_words,
                        speech_intervals=intervals,
                        subtitles=subtitles,
                        mouth_events=mouth_events,
                        timing_provenance=result.timing_provenance,
                        status=AudioStatus.COMPLETE,
                        warnings=art_warnings,
                        limitations=[
                            "Mouth events are approximate heuristics, not phoneme-accurate lip-sync."
                        ],
                    )
                    self.database.save_audio_artifact(art)
                    artifacts.append(art)
                    artifacts_by_scene[scene.scene_id] = art
                    synthesized_count += 1
                    total_audio_dur += measured_dur
                    warnings.extend(art_warnings)
                except (TTSProviderError, Exception) as exc:
                    msg = str(exc)
                    failed_scene_ids.append(scene.scene_id)
                    warnings.append(f"Scene '{scene.scene_id}' synthesis failed: {msg}")
                    art = AudioArtifact(
                        artifact_id=artifact_id,
                        cache_key=cache_key,
                        storyboard_id=storyboard.storyboard_id,
                        scene_id=scene.scene_id,
                        chapter_id=chapter.chapter_id,
                        commit_sha=storyboard.commit_sha,
                        original_narration=orig_text,
                        spoken_narration=norm.spoken_text,
                        pronunciation_mappings=norm.mappings,
                        pronunciation_version=norm.dictionary_version,
                        voice_config=cfg,
                        timing_provenance=TimingProvenance.NONE,
                        status=AudioStatus.FAILED,
                        error_message=msg,
                        warnings=[msg],
                    )
                    self.database.save_audio_artifact(art)
                    artifacts.append(art)
                    artifacts_by_scene[scene.scene_id] = art

        if not failed_scene_ids:
            overall = AudioStatus.COMPLETE
        elif len(failed_scene_ids) < len(artifacts):
            overall = AudioStatus.PARTIAL
        else:
            overall = AudioStatus.FAILED

        narration_audio = NarrationAudio(
            storyboard_id=storyboard.storyboard_id,
            status=overall,
            provider=self.provider.name,
            voice_config=cfg,
            artifacts=artifacts,
            failed_scene_ids=failed_scene_ids,
            total_audio_duration_seconds=round(total_audio_dur, 4),
            cache_hits=cache_hits,
            synthesized_count=synthesized_count,
            warnings=warnings,
            limitations=[
                "Edge TTS is an online service with potential availability and rate limitations.",
                "Mouth animation uses approximate heuristic events, not phoneme-accurate lip-sync.",
            ],
        )

        timeline = compile_video_timeline(
            storyboard,
            artifacts_by_scene,
            voice_config=cfg,
            intro_padding_seconds=intro_pad,
            outro_padding_seconds=outro_pad,
            pronunciation=self.pronunciation,
        )
        self.database.save_video_timeline(timeline)
        return narration_audio, timeline
