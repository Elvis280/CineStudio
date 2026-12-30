"""Audio normalization, captions and mouth timing used by the video pipeline."""
from pathlib import Path

from backend.audio.audio_processor import safe_audio_path
from backend.audio.pronunciation import PronunciationNormalizer
from backend.audio.subtitles import build_subtitle_segments, format_json_captions, format_srt, format_vtt
from backend.audio.visemes import build_mouth_events
from backend.models.audio import TimingProvenance, WordTiming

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

def test_subtitles_and_mouth_events() -> None:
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

def test_beat_time_follows_actual_spoken_words():
    from backend.orchestration.pipeline import _resolve_beat_time
    words = [
        {"word":"HTTP","start_seconds":1.5},
        {"word":"request","start_seconds":1.9},
        {"word":"starts","start_seconds":2.1}
    ]
    assert _resolve_beat_time({"trigger_phrase":"HTTP request"}, [], 8.0, 0, 1, words)==1.5


def test_edge_recovery_classifies_upstream_voice_failure():
    import asyncio
    from edge_tts.exceptions import ConnectionClosedBeforeAudio
    from backend.audio.edge_tts_provider import EdgeTTSProvider
    from backend.audio.provider import TTSProviderError
    from backend.models.audio import VoiceConfig
    from backend.orchestration.errors import describe_failure

    provider = EdgeTTSProvider(max_retries=1, retry_delay_seconds=0.1)
    calls = []
    async def unavailable(*args):
        calls.append(True)
        raise ConnectionClosedBeforeAudio("private upstream response")
    provider._stream_once = unavailable
    async def run():
        try:
            await provider.synthesize("test narration", VoiceConfig(voice="en-AU-WilliamMultilingualNeural"), timeout_seconds=1)
        except TTSProviderError as exc:
            assert exc.category == "edge_voice_unavailable"
            assert exc.retryable
            error = describe_failure("audio_synthesis", exc)
            assert error.error_type == "EdgeVoiceUnavailable"
            assert "private upstream response" not in error.message
        else:
            raise AssertionError("Expected a typed speech failure")
    asyncio.run(run())
    assert len(calls) == 2


def test_edge_word_boundaries_and_nested_retry_disabled():
    import asyncio
    from types import SimpleNamespace
    from backend.audio.edge_tts_provider import EdgeTTSProvider
    from backend.models.audio import VoiceConfig

    options = {}
    class Communicate:
        def __init__(self, **kwargs):
            options.update(kwargs)
        async def stream(self):
            yield {"type": "audio", "data": b"mp3"}
            yield {"type": "WordBoundary", "text": "test", "offset": 1000000, "duration": 2000000}

    provider = EdgeTTSProvider(max_retries=0)
    result = asyncio.run(provider._stream_once(SimpleNamespace(Communicate=Communicate), "test", VoiceConfig(voice="en-AU-WilliamMultilingualNeural"), 90))
    assert options["max_retries"] == 0
    assert options["receive_timeout"] == 30
    assert result.word_timings[0].start_seconds == 0.1
