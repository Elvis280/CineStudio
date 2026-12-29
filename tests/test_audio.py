"""Automated unit & integration tests for Milestone 5 audio synthesis and synchronization."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
import pytest_asyncio

from backend.audio.audio_processor import safe_audio_path
from backend.audio.audio_service import AudioService, compute_audio_cache_key
from backend.audio.pronunciation import PronunciationNormalizer
from backend.audio.provider import AudioProvider, SynthesisResult, TTSProviderError
from backend.audio.subtitles import build_subtitle_segments, format_json_captions, format_srt, format_vtt
from backend.audio.synchronization import (
    compile_video_timeline,
    compute_adaptive_scene_duration,
    resolve_animation_cues,
)
from backend.audio.timing import build_speech_intervals, normalize_word_timings
from backend.audio.visemes import build_mouth_events
from backend.config import Settings
from backend.main import create_app
from backend.models.audio import AudioStatus, TimingProvenance, VoiceConfig, WordTiming
from backend.models.generation import GenerationMode, GenerationRecord, GenerationStatus
from backend.models.repository import RepositoryIdentity
from backend.models.storyboard import (
    AnimationAction,
    AnimationCue,
    NarrationSegment,
    SceneTemplate,
    VideoChapter,
    VideoScene,
    VideoStoryboard,
)
from backend.storage.database import RepositoryDatabase


class FakeAudioProvider(AudioProvider):
    name = "fake_tts"

    def __init__(self, *, fail_scenes: set[str] | None = None, words: list[WordTiming] | None = None) -> None:
        self.calls: list[str] = []
        self.fail_texts: set[str] = fail_scenes or set()
        self.words = words

    async def synthesize(self, text: str, voice_config: VoiceConfig, *, timeout_seconds: float = 45.0) -> SynthesisResult:
        self.calls.append(text)
        if any(tok in text for tok in self.fail_texts):
            raise TTSProviderError("Simulated TTS failure", category="network_error", retryable=True)
        wlist = self.words if self.words is not None else _make_words(text)
        return SynthesisResult(
            audio_bytes=b"FAKE_MP3_BYTES_" + text.encode("utf-8")[:16],
            audio_format="mp3",
            word_timings=wlist,
            timing_provenance=TimingProvenance.EDGE_TTS_WORD_BOUNDARY if wlist else TimingProvenance.NONE,
        )


def _make_words(text: str) -> list[WordTiming]:
    out = []
    t = 0.2
    for tok in text.split():
        out.append(
            WordTiming(
                word=tok,
                start_seconds=round(t, 4),
                end_seconds=round(t + 0.3, 4),
                duration_seconds=0.3,
                provenance=TimingProvenance.EDGE_TTS_WORD_BOUNDARY,
            )
        )
        t += 0.35
    return out


def _sample_storyboard(sb_id: str = "sb:test:audio") -> VideoStoryboard:
    s1 = VideoScene(
        scene_id="s1",
        chapter_id="c1",
        template=SceneTemplate.MASCOT_INTRO,
        title="Intro",
        narration=[NarrationSegment(segment_id="n1", text="Flask uses HTTP APIs and Flask routes requests.")],
        animation_cues=[
            AnimationCue(cue_id="q1", action=AnimationAction.ENTER, target_id="mascot", scene_event="scene_start"),
            AnimationCue(cue_id="q2", action=AnimationAction.REVEAL, target_id="node_flask", trigger_phrase="flask", occurrence_index=0),
            AnimationCue(cue_id="q3", action=AnimationAction.HIGHLIGHT, target_id="node_routes", trigger_phrase="Flask", occurrence_index=1),
            AnimationCue(cue_id="q4", action=AnimationAction.EXPLAIN, target_id="node_api", trigger_phrase="HTTP APIs", occurrence_index=0),
            AnimationCue(cue_id="q5", action=AnimationAction.DRAW, target_id="node_missing", trigger_phrase="nonexistent phrase", occurrence_index=0),
        ],
    )
    s2 = VideoScene(
        scene_id="s2",
        chapter_id="c1",
        template=SceneTemplate.DIAGRAM_OVERVIEW,
        title="Second",
        narration=[NarrationSegment(segment_id="n2", text="FailToken triggers retry behavior.")],
        animation_cues=[
            AnimationCue(cue_id="q6", action=AnimationAction.EXIT, target_id="mascot", scene_event="scene_end", duration_hint_ms=500),
        ],
    )
    return VideoStoryboard(
        storyboard_id=sb_id,
        identity=RepositoryIdentity(owner="pallets", repo="flask", canonical_url="https://github.com/pallets/flask"),
        commit_sha="abc123",
        mode="OVERVIEW",
        repository_category="library_or_framework",
        title="Test Storyboard",
        summary="Test",
        provider_name="mock",
        model_name="mock",
        is_mock=True,
        prompt_version="v1",
        chapters=[
            VideoChapter(
                chapter_id="c1",
                order=1,
                title="Chapter 1",
                learning_objective="Learn",
                explanation_scope="overview",
                scenes=[s1, s2],
            )
        ],
    )


def _test_settings(tmp_path: Path) -> Settings:
    return Settings(
        github_token=None,
        database_path=tmp_path / "test.db",
        max_index_files=100,
        max_file_size_bytes=10_000,
        max_total_download_bytes=100_000,
        audio_cache_dir=tmp_path / "audio_cache",
        scene_intro_padding_seconds=0.5,
        scene_outro_padding_seconds=0.5,
    )


def test_pronunciation_normalizer_preserves_mappings() -> None:
    norm = PronunciationNormalizer()
    res = norm.normalize("Flask handles HTTP and HTTPS APIs using WSGI, SQL, JSON, and PyTorch.")
    assert "H T T P" in res.spoken_text
    assert "H T T P S" in res.spoken_text
    assert "whiskey" in res.spoken_text
    assert "sequel" in res.spoken_text
    assert "jay-sawn" in res.spoken_text
    assert "Pie-Torch" in res.spoken_text
    orig_terms = {m.original_term for m in res.mappings}
    assert {"HTTP", "HTTPS", "APIs", "WSGI", "SQL", "JSON", "PyTorch"}.issubset(orig_terms)


def test_word_timing_normalization_and_speech_intervals() -> None:
    raw = [
        WordTiming(word="hello", start_seconds=0.5, end_seconds=0.9, duration_seconds=0.4),
        WordTiming(word="world", start_seconds=0.8, end_seconds=1.3, duration_seconds=0.5),
        WordTiming(word="later", start_seconds=2.0, end_seconds=2.8, duration_seconds=0.8),
        WordTiming(word="past", start_seconds=3.5, end_seconds=4.0, duration_seconds=0.5),
    ]
    cleaned, warns = normalize_word_timings(raw, measured_duration_seconds=2.5)
    assert len(cleaned) == 3
    assert cleaned[1].start_seconds == cleaned[0].end_seconds
    assert cleaned[2].end_seconds == 2.5
    assert any("past audio duration" in w for w in warns)

    intervals = build_speech_intervals(cleaned, max_gap_seconds=0.3)
    assert len(intervals) == 2
    assert intervals[0].word_count == 2
    assert intervals[1].word_count == 1


def test_phrase_resolution_repeated_pronunciation_and_missing() -> None:
    sb = _sample_storyboard()
    scene = sb.chapters[0].scenes[0]
    norm = PronunciationNormalizer()
    spoken = norm.normalize(scene.full_narration_text).spoken_text
    words = _make_words(spoken)

    resolved, warns = resolve_animation_cues(
        scene.animation_cues,
        words,
        intro_padding_seconds=0.5,
        audio_duration_seconds=10.0,
        scene_duration_seconds=11.0,
        pronunciation=norm,
    )
    by_id = {c.cue_id: c for c in resolved}
    assert by_id["q1"].resolved_time_seconds == 0.0
    assert by_id["q2"].resolved_time_seconds is not None
    assert by_id["q3"].resolved_time_seconds is not None
    assert by_id["q3"].resolved_time_seconds > by_id["q2"].resolved_time_seconds
    assert by_id["q4"].resolution_method == "spoken_phrase_match"
    assert by_id["q5"].resolved_time_seconds is None
    assert by_id["q5"].resolution_method == "unresolved"
    assert len(warns) == 1


def test_adaptive_duration_subtitles_and_mouth_events() -> None:
    dur = compute_adaptive_scene_duration(4.0, intro_padding_seconds=0.45, outro_padding_seconds=0.65, visual_hold_seconds=0.5)
    assert dur == 5.6

    words = _make_words("Welcome to RepoSketch. This builds clean videos.")
    subs = build_subtitle_segments(words, max_words_per_segment=4)
    assert len(subs) >= 2
    assert "-->" in format_srt(subs)
    assert format_vtt(subs).startswith("WEBVTT")
    assert isinstance(format_json_captions(subs), list)

    mouths = build_mouth_events(words, total_duration_seconds=5.0)
    assert mouths[0].state == "rest"
    assert mouths[-1].state == "rest"
    assert all(m.method == "approximate_heuristic" for m in mouths)


def test_subtitles_preserve_original_technical_text() -> None:
    orig = "Flask handles HTTP APIs and WSGI routing."
    norm = PronunciationNormalizer()
    spoken = norm.normalize(orig).spoken_text
    spoken_words = _make_words(spoken)
    subs = build_subtitle_segments(spoken_words, original_text=orig, pronunciation=norm, max_chars_per_line=80)
    joined = " ".join(s.text for s in subs)
    assert "HTTP" in joined
    assert "APIs" in joined
    assert "WSGI" in joined
    assert "whiskey" not in joined.lower()
    assert "H T T P" not in joined


def test_safe_audio_path_rejects_traversal(tmp_path: Path) -> None:
    p = safe_audio_path(tmp_path, "../../etc/passwd", "mp3")
    assert tmp_path.resolve() in p.parents


@pytest.mark.asyncio
async def test_audio_service_cache_reuse_and_partial_retry(tmp_path: Path) -> None:
    settings = _test_settings(tmp_path)
    db = RepositoryDatabase(settings.database_path)
    db.initialize()
    sb = _sample_storyboard()

    provider = FakeAudioProvider(fail_scenes={"FailToken"})
    service = AudioService(settings, db, provider=provider)

    with patch("backend.audio.audio_service.probe_audio_duration", return_value=4.5):
        na1, tl1 = await service.synthesize_storyboard(sb)
        assert na1.status == AudioStatus.PARTIAL
        assert na1.failed_scene_ids == ["s2"]
        assert na1.synthesized_count == 1
        assert na1.cache_hits == 0
        assert tl1.total_duration_seconds > 0

        # Retry after clearing failure — s1 MUST come from cache without re-synthesizing
        provider.fail_texts.clear()
        calls_before = len(provider.calls)
        na2, tl2 = await service.synthesize_storyboard(sb, retry_failed_only=True)
        assert na2.status == AudioStatus.COMPLETE
        assert na2.cache_hits == 1
        assert na2.synthesized_count == 1
        assert len(provider.calls) == calls_before + 1
        assert tl2.status == AudioStatus.COMPLETE


@pytest.mark.asyncio
async def test_audio_api_endpoints(tmp_path: Path) -> None:
    settings = _test_settings(tmp_path)
    provider = FakeAudioProvider()
    app = create_app(settings=settings, audio_provider=provider)
    db: RepositoryDatabase = app.state.database
    db.initialize()

    sb = _sample_storyboard("sb:api:test")
    rec = GenerationRecord(
        storyboard_id=sb.storyboard_id,
        identity=sb.identity,
        commit_sha=sb.commit_sha,
        mode=GenerationMode.OVERVIEW,
        status=GenerationStatus.COMPLETE,
        provider_name="mock",
        model_name="mock",
        is_mock=True,
        prompt_version="v1",
        context_fingerprint="fp1",
        storyboard=sb,
    )
    db.save_generation_record(rec)

    transport = httpx.ASGITransport(app=app)
    with patch("backend.audio.audio_service.probe_audio_duration", return_value=3.2):
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            r_post = await client.post(f"/api/storyboards/{sb.storyboard_id}/audio", json={})
            assert r_post.status_code == 200
            data = r_post.json()
            assert data["narration_audio"]["status"] == "complete"
            assert data["timeline"]["total_duration_seconds"] > 0

            r_status = await client.get(f"/api/storyboards/{sb.storyboard_id}/audio")
            assert r_status.status_code == 200
            assert r_status.json()["scene_count"] == 2

            r_tl = await client.get(f"/api/storyboards/{sb.storyboard_id}/timeline")
            assert r_tl.status_code == 200
            assert len(r_tl.json()["scenes"]) == 2

            r_scene = await client.get(f"/api/storyboards/{sb.storyboard_id}/scenes/s1/timing")
            assert r_scene.status_code == 200
            assert r_scene.json()["scene_id"] == "s1"

            r_404 = await client.get("/api/storyboards/nonexistent/timeline")
            assert r_404.status_code == 404
