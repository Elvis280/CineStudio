"""Deterministic approximate mouth-event scheduling (NOT phoneme-accurate lip-sync)."""

from __future__ import annotations

import re

from backend.models.audio import MouthEvent, WordTiming

_ALPHA_RE = re.compile(r"[^a-z]")


def _classify_mouth_state(fragment: str) -> str:
    """Heuristic mapping from character cluster to compatible renderer mouth state."""
    if not fragment:
        return "rest"
    if any(c in fragment for c in ("m", "b", "p")):
        return "closed"
    if "oo" in fragment or "u" in fragment:
        return "puckered"
    if "o" in fragment:
        return "rounded"
    if any(c in fragment for c in ("f", "v")):
        return "teeth"
    if any(c in fragment for c in ("a",)):
        return "wide_open"
    if any(c in fragment for c in ("e", "i", "y")):
        return "small_open"
    return "small_open"


def build_mouth_events(
    timings: list[WordTiming],
    *,
    total_duration_seconds: float | None = None,
    silence_gap_seconds: float = 0.22,
    offset_seconds: float = 0.0,
) -> list[MouthEvent]:
    """Generate deterministic approximate mouth events from word timings, resting in silence."""
    if not timings:
        return [
            MouthEvent(
                time_seconds=0.0,
                duration_seconds=round(total_duration_seconds or 0.0, 4),
                state="rest",
                method="approximate_heuristic",
            )
        ]

    events: list[MouthEvent] = [
        MouthEvent(
            time_seconds=0.0,
            duration_seconds=round(max(0.0, timings[0].start_seconds + offset_seconds), 4),
            state="rest",
            method="approximate_heuristic",
        )
    ]

    prev_end = max(0.0, offset_seconds)
    for wt in timings:
        w_start = max(0.0, wt.start_seconds + offset_seconds)
        w_end = max(w_start + 0.08, wt.end_seconds + offset_seconds)
        if w_start - prev_end >= silence_gap_seconds:
            events.append(
                MouthEvent(
                    time_seconds=round(prev_end, 4),
                    duration_seconds=round(w_start - prev_end, 4),
                    state="rest",
                    method="approximate_heuristic",
                )
            )

        clean = _ALPHA_RE.sub("", wt.word.lower())
        dur = w_end - w_start
        if len(clean) >= 5 and dur >= 0.28:
            # Split longer words into two deterministic mouth beats for livelier motion.
            mid = len(clean) // 2
            first_state = _classify_mouth_state(clean[:mid])
            second_state = _classify_mouth_state(clean[mid:])
            half = dur / 2.0
            events.append(
                MouthEvent(
                    time_seconds=round(w_start, 4),
                    duration_seconds=round(half, 4),
                    state=first_state,
                    word=wt.word,
                    method="approximate_heuristic",
                )
            )
            events.append(
                MouthEvent(
                    time_seconds=round(w_start + half, 4),
                    duration_seconds=round(half, 4),
                    state=second_state,
                    word=wt.word,
                    method="approximate_heuristic",
                )
            )
        else:
            events.append(
                MouthEvent(
                    time_seconds=round(w_start, 4),
                    duration_seconds=round(dur, 4),
                    state=_classify_mouth_state(clean),
                    word=wt.word,
                    method="approximate_heuristic",
                )
            )
        prev_end = w_end

    # Return to resting mouth after the final spoken word.
    tail_dur = 0.25
    if total_duration_seconds is not None and total_duration_seconds > prev_end:
        tail_dur = total_duration_seconds - prev_end
    events.append(
        MouthEvent(
            time_seconds=round(prev_end, 4),
            duration_seconds=round(max(0.0, tail_dur), 4),
            state="rest",
            method="approximate_heuristic",
        )
    )
    return events
