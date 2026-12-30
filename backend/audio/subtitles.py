"""Readable phrase-level subtitle generation (SRT, WebVTT, and JSON captions)."""

from __future__ import annotations

import re
import unicodedata

from backend.audio.pronunciation import PronunciationNormalizer
from backend.models.audio import SubtitleSegment, WordTiming



def _norm_tok(token: str) -> str:
    return "".join(c for c in (token or "").casefold() if unicodedata.category(c)[0] in {"L","M","N"})


def project_timings_to_original_text(
    timings: list[WordTiming],
    original_text: str,
    *,
    pronunciation: PronunciationNormalizer | None = None,
) -> list[WordTiming]:
    """Map spoken TTS word timings back to original display tokens so captions show HTTP, WSGI, API, etc."""
    if not timings or not (original_text or "").strip():
        return timings

    normalizer = pronunciation or PronunciationNormalizer()
    norm = normalizer.normalize(original_text)
    orig_words = [w for w in original_text.split() if w.strip()]
    if not orig_words:
        return timings

    # Build a deterministic list of (original_word, spoken_token_count)
    # Walk original words and expand any pronunciation replacement span.
    spans: list[tuple[int, int, str]] = [
        (m.original_start, m.original_end, m.spoken_term) for m in norm.mappings
    ]
    projected: list[WordTiming] = []
    t_idx = 0
    cursor = 0
    total_t = len(timings)

    for match in re.finditer(r"\S+", original_text):
        w_start, w_end = match.span()
        raw_word = match.group(0)
        # Check if this word overlaps a pronunciation mapping
        spoken_piece = raw_word
        for ms, me, sterm in spans:
            if w_start < me and w_end > ms:
                # Replace only the overlapping slice within this word
                o_lo = max(0, ms - w_start)
                o_hi = min(len(raw_word), me - w_start)
                spoken_piece = raw_word[:o_lo] + sterm + raw_word[o_hi:]
                break

        spoken_parts = [p for p in spoken_piece.split() if _norm_tok(p)]
        consume = max(1, len(spoken_parts))

        if t_idx >= total_t:
            break

        # Advance cautiously: if next spoken timing looks aligned, consume `consume` timings
        start_wt = timings[t_idx]
        end_idx = min(total_t - 1, t_idx + consume - 1)
        end_wt = timings[end_idx]

        # If a single multi-word replacement merged by TTS (e.g. "API's" -> 1 token), don't over-consume
        if consume > 1 and t_idx < total_t:
            first_norm = _norm_tok(start_wt.word)
            exp_first = _norm_tok(spoken_parts[0]) if spoken_parts else ""
            if exp_first and first_norm != exp_first and t_idx + 1 < total_t:
                # Keep timing span minimal to avoid drifting subsequent words
                end_idx = t_idx
                end_wt = timings[end_idx]

        projected.append(
            WordTiming(
                word=raw_word,
                start_seconds=start_wt.start_seconds,
                end_seconds=max(start_wt.start_seconds + 0.02, end_wt.end_seconds),
                duration_seconds=round(max(0.02, end_wt.end_seconds - start_wt.start_seconds), 4),
                provenance=start_wt.provenance,
            )
        )
        t_idx = end_idx + 1
        cursor = w_end

    # If the original text was structurally very different and we dropped too many words, fall back cleanly
    if len(projected) < max(1, int(len(orig_words) * 0.65)):
        return timings
    return projected


def _format_timestamp(seconds: float, *, decimal_sep: str) -> str:
    ms_total = max(0, int(round(seconds * 1000)))
    hours = ms_total // 3_600_000
    rem = ms_total % 3_600_000
    minutes = rem // 60_000
    rem %= 60_000
    secs = rem // 1_000
    ms = rem % 1_000
    return f"{hours:02d}:{minutes:02d}:{secs:02d}{decimal_sep}{ms:03d}"


def build_subtitle_segments(
    timings: list[WordTiming],
    *,
    original_text: str | None = None,
    pronunciation: PronunciationNormalizer | None = None,
    max_chars_per_line: int = 44,
    max_words_per_segment: int = 9,
    max_duration_seconds: float = 4.2,
    pause_break_seconds: float = 0.45,
    offset_seconds: float = 0.0,
    start_index: int = 1,
) -> list[SubtitleSegment]:
    """Group word timings into readable phrase-level caption segments preserving original technical text."""
    if not timings:
        return []

    display_timings = (
        project_timings_to_original_text(timings, original_text, pronunciation=pronunciation)
        if original_text
        else timings
    )

    segments: list[SubtitleSegment] = []
    bucket: list[tuple[int, WordTiming]] = []

    def flush() -> None:
        if not bucket:
            return
        text = " ".join(w.word for _, w in bucket).strip()
        start = max(0.0, bucket[0][1].start_seconds + offset_seconds)
        end = max(start + 0.15, bucket[-1][1].end_seconds + offset_seconds)
        segments.append(
            SubtitleSegment(
                index=start_index + len(segments),
                start_seconds=round(start, 4),
                end_seconds=round(end, 4),
                text=text,
                word_indices=[i for i, _ in bucket],
            )
        )
        bucket.clear()

    for idx, wt in enumerate(display_timings):
        if bucket:
            prev = bucket[-1][1]
            cur_text = " ".join(w.word for _, w in bucket) + " " + wt.word
            cur_dur = wt.end_seconds - bucket[0][1].start_seconds
            gap = wt.start_seconds - prev.end_seconds
            ends_sentence = prev.word.endswith((".", "!", "?"))
            if (
                ends_sentence
                or gap >= pause_break_seconds
                or len(bucket) >= max_words_per_segment
                or len(cur_text) > max_chars_per_line
                or cur_dur > max_duration_seconds
            ):
                flush()
        bucket.append((idx, wt))

    flush()
    return segments


def format_srt(segments: list[SubtitleSegment]) -> str:
    """Serialize subtitle segments to SubRip (.srt) format."""
    blocks: list[str] = []
    for i, seg in enumerate(segments, start=1):
        start = _format_timestamp(seg.start_seconds, decimal_sep=",")
        end = _format_timestamp(seg.end_seconds, decimal_sep=",")
        blocks.append(f"{i}\n{start} --> {end}\n{seg.text}")
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def format_vtt(segments: list[SubtitleSegment]) -> str:
    """Serialize subtitle segments to WebVTT (.vtt) format."""
    lines = ["WEBVTT", ""]
    for seg in segments:
        start = _format_timestamp(seg.start_seconds, decimal_sep=".")
        end = _format_timestamp(seg.end_seconds, decimal_sep=".")
        lines.append(f"{start} --> {end}")
        lines.append(seg.text)
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def format_json_captions(segments: list[SubtitleSegment]) -> list[dict]:
    """Serialize subtitle segments for direct renderer consumption."""
    return [seg.model_dump() for seg in segments]


def build_english_display_subtitles(spoken_timings, segments, *, pronunciation=None, offset_seconds=0.0):
    """Use the measured localized paragraph boundaries to place English
    captions. English words within a translated paragraph are estimated, not
    claimed to be phoneme- or word-aligned to Hindi speech.
    """
    from backend.models.audio import WordTiming, TimingProvenance
    if not spoken_timings:return []
    speech=" ".join(s.spoken_text or s.text for s in segments)
    projected=project_timings_to_original_text(spoken_timings,speech,pronunciation=pronunciation)
    if not projected:return []
    # Each localized paragraph consumes its projected spoken words; the last
    # paragraph is bounded by the real final measured word.
    translated=[]
    cursor=0
    for i,seg in enumerate(segments):
        words=seg.text.split()
        count=len((seg.spoken_text or seg.text).split())
        if not words:continue
        lo=min(cursor,len(projected)-1)
        hi=len(projected)-1 if i==len(segments)-1 else min(len(projected)-1,lo+max(1,count)-1)
        a=projected[lo].start_seconds;b=projected[hi].end_seconds
        if b<=a:b=a+.02
        total=sum(max(1,len(w)) for w in words)
        pos=a
        for j,w in enumerate(words):
            end=b if j==len(words)-1 else pos+(b-a)*max(1,len(w))/total
            translated.append(WordTiming(word=w,start_seconds=pos,end_seconds=end,duration_seconds=max(0,end-pos),provenance=TimingProvenance.ESTIMATED_FALLBACK))
            pos=end
        cursor=hi+1
    return build_subtitle_segments(translated,offset_seconds=offset_seconds)
