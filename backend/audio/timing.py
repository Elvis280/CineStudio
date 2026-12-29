"""Word-boundary normalization, clamping, and speech-interval extraction."""

from __future__ import annotations

from backend.models.audio import SpeechInterval, TimingProvenance, WordTiming


def normalize_word_timings(
    timings: list[WordTiming],
    *,
    measured_duration_seconds: float | None = None,
) -> tuple[list[WordTiming], list[str]]:
    """Sort, clamp, and deduplicate word timings against actual measured duration."""
    warnings: list[str] = []
    if not timings:
        return [], ["No word-boundary timings available."]

    ordered = sorted(timings, key=lambda w: (w.start_seconds, w.end_seconds))
    cleaned: list[WordTiming] = []
    prev_end = 0.0

    for wt in ordered:
        word = wt.word.strip()
        if not word:
            continue
        start = max(0.0, wt.start_seconds)
        end = max(start, wt.end_seconds)
        if measured_duration_seconds is not None and measured_duration_seconds > 0.0:
            if start > measured_duration_seconds:
                warnings.append(
                    f"Dropped word '{word}' starting at {start:.3f}s past audio duration {measured_duration_seconds:.3f}s."
                )
                continue
            end = min(end, measured_duration_seconds)
        if start < prev_end - 0.02:
            warnings.append(f"Overlapping timing clamped for word '{word}'.")
            start = prev_end
            end = max(start, end)
        cleaned.append(
            WordTiming(
                word=word,
                start_seconds=round(start, 4),
                end_seconds=round(end, 4),
                duration_seconds=round(max(0.0, end - start), 4),
                provenance=wt.provenance,
            )
        )
        prev_end = end

    return cleaned, warnings


def build_speech_intervals(
    timings: list[WordTiming],
    *,
    max_gap_seconds: float = 0.35,
) -> list[SpeechInterval]:
    """Merge contiguous word timings into speech intervals separated by noticeable pauses."""
    if not timings:
        return []
    ordered = sorted(timings, key=lambda w: (w.start_seconds, w.end_seconds))
    intervals: list[SpeechInterval] = []

    cur_start = ordered[0].start_seconds
    cur_end = ordered[0].end_seconds
    cur_count = 1

    for wt in ordered[1:]:
        if wt.start_seconds - cur_end <= max_gap_seconds:
            cur_end = max(cur_end, wt.end_seconds)
            cur_count += 1
        else:
            intervals.append(
                SpeechInterval(
                    start_seconds=round(cur_start, 4),
                    end_seconds=round(cur_end, 4),
                    word_count=cur_count,
                )
            )
            cur_start = wt.start_seconds
            cur_end = wt.end_seconds
            cur_count = 1

    intervals.append(
        SpeechInterval(
            start_seconds=round(cur_start, 4),
            end_seconds=round(cur_end, 4),
            word_count=cur_count,
        )
    )
    return intervals


def has_real_timings(timings: list[WordTiming]) -> bool:
    return any(
        w.provenance in {TimingProvenance.EDGE_TTS_WORD_BOUNDARY, TimingProvenance.WHISPER_ALIGNED}
        for w in timings
    )
