"""Phrase-to-timestamp resolution, adaptive scene durations, and video timeline compiler."""

from __future__ import annotations

import re

from backend.audio.pronunciation import PronunciationNormalizer
from backend.audio.subtitles import build_subtitle_segments
from backend.audio.visemes import build_mouth_events
from backend.models.audio import AudioArtifact, AudioStatus, VoiceConfig, WordTiming
from backend.models.storyboard import AnimationCue, VideoScene, VideoStoryboard
from backend.models.timeline import (
    ChapterTimeline,
    ResolvedAnimationCue,
    SceneTimeline,
    VideoTimeline,
)

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def tokenize_normalized(text: str) -> list[str]:
    """Lowercase alphanumeric tokens stripped of punctuation for resilient phrase matching."""
    return _TOKEN_RE.findall((text or "").lower())


def _find_phrase_occurrence(
    haystack_tokens: list[str],
    needle_tokens: list[str],
    occurrence_index: int,
) -> int | None:
    if not needle_tokens or len(needle_tokens) > len(haystack_tokens):
        return None
    matches: list[int] = []
    span = len(needle_tokens)
    for i in range(len(haystack_tokens) - span + 1):
        if haystack_tokens[i : i + span] == needle_tokens:
            matches.append(i)
    if 0 <= occurrence_index < len(matches):
        return matches[occurrence_index]
    return None


def resolve_animation_cues(
    cues: list[AnimationCue],
    word_timings: list[WordTiming],
    *,
    intro_padding_seconds: float,
    audio_duration_seconds: float,
    scene_duration_seconds: float,
    pronunciation: PronunciationNormalizer | None = None,
) -> tuple[list[ResolvedAnimationCue], list[str]]:
    """Resolve storyboard animation cues into deterministic scene-local timestamps."""
    resolved: list[ResolvedAnimationCue] = []
    warnings: list[str] = []

    spoken_tokens: list[str] = []
    token_to_word_idx: list[int] = []
    for idx, wt in enumerate(word_timings):
        toks = tokenize_normalized(wt.word)
        for tok in toks:
            spoken_tokens.append(tok)
            token_to_word_idx.append(idx)

    prev_end_time = intro_padding_seconds
    normalizer = pronunciation or PronunciationNormalizer()

    for cue in cues:
        dur = (cue.duration_hint_ms / 1000.0) if cue.duration_hint_ms else 0.5
        dur = max(0.1, dur)

        # 1. Explicit scene-relative events
        if cue.scene_event == "scene_start":
            t = 0.0
            resolved.append(
                ResolvedAnimationCue(
                    cue_id=cue.cue_id,
                    action=cue.action,
                    target_id=cue.target_id,
                    scene_event=cue.scene_event,
                    resolved_time_seconds=round(t, 4),
                    duration_seconds=round(min(dur, scene_duration_seconds), 4),
                    resolution_method="scene_event",
                )
            )
            prev_end_time = min(scene_duration_seconds, t + dur)
            continue

        if cue.scene_event == "scene_end":
            t = max(0.0, scene_duration_seconds - dur)
            resolved.append(
                ResolvedAnimationCue(
                    cue_id=cue.cue_id,
                    action=cue.action,
                    target_id=cue.target_id,
                    scene_event=cue.scene_event,
                    resolved_time_seconds=round(t, 4),
                    duration_seconds=round(min(dur, scene_duration_seconds - t), 4),
                    resolution_method="scene_event",
                )
            )
            prev_end_time = scene_duration_seconds
            continue

        if cue.scene_event == "after_previous":
            t = min(max(0.0, prev_end_time), max(0.0, scene_duration_seconds - 0.1))
            resolved.append(
                ResolvedAnimationCue(
                    cue_id=cue.cue_id,
                    action=cue.action,
                    target_id=cue.target_id,
                    scene_event=cue.scene_event,
                    resolved_time_seconds=round(t, 4),
                    duration_seconds=round(min(dur, max(0.0, scene_duration_seconds - t)), 4),
                    resolution_method="scene_event",
                )
            )
            prev_end_time = min(scene_duration_seconds, t + dur)
            continue

        # 2. Phrase-triggered cue (try raw normalized tokens, then spoken pronunciation form)
        if cue.trigger_phrase:
            raw_tokens = tokenize_normalized(cue.trigger_phrase)
            match_idx = _find_phrase_occurrence(spoken_tokens, raw_tokens, cue.occurrence_index)
            method = "phrase_match"

            if match_idx is None:
                norm_phrase = normalizer.normalize(cue.trigger_phrase).spoken_text
                alt_tokens = tokenize_normalized(norm_phrase)
                if alt_tokens != raw_tokens:
                    match_idx = _find_phrase_occurrence(spoken_tokens, alt_tokens, cue.occurrence_index)
                    method = "spoken_phrase_match"

            if match_idx is not None:
                word_idx = token_to_word_idx[match_idx]
                local_t = intro_padding_seconds + word_timings[word_idx].start_seconds
                local_t = min(max(0.0, local_t), max(0.0, scene_duration_seconds - 0.1))
                resolved.append(
                    ResolvedAnimationCue(
                        cue_id=cue.cue_id,
                        action=cue.action,
                        target_id=cue.target_id,
                        trigger_phrase=cue.trigger_phrase,
                        occurrence_index=cue.occurrence_index,
                        resolved_time_seconds=round(local_t, 4),
                        duration_seconds=round(min(dur, max(0.0, scene_duration_seconds - local_t)), 4),
                        resolution_method=method,
                        matched_text=word_timings[word_idx].word,
                    )
                )
                prev_end_time = min(scene_duration_seconds, local_t + dur)
            else:
                msg = (
                    f"Unresolved trigger phrase '{cue.trigger_phrase}' "
                    f"(occurrence={cue.occurrence_index}) for cue '{cue.cue_id}'."
                )
                warnings.append(msg)
                resolved.append(
                    ResolvedAnimationCue(
                        cue_id=cue.cue_id,
                        action=cue.action,
                        target_id=cue.target_id,
                        trigger_phrase=cue.trigger_phrase,
                        occurrence_index=cue.occurrence_index,
                        resolved_time_seconds=None,
                        duration_seconds=round(dur, 4),
                        resolution_method="unresolved",
                        warning=msg,
                    )
                )
            continue

        msg = f"Cue '{cue.cue_id}' has neither trigger_phrase nor scene_event."
        warnings.append(msg)
        resolved.append(
            ResolvedAnimationCue(
                cue_id=cue.cue_id,
                action=cue.action,
                target_id=cue.target_id,
                resolved_time_seconds=None,
                duration_seconds=round(dur, 4),
                resolution_method="unresolved",
                warning=msg,
            )
        )

    return resolved, warnings


def compute_adaptive_scene_duration(
    audio_duration_seconds: float,
    *,
    intro_padding_seconds: float = 0.45,
    outro_padding_seconds: float = 0.65,
    min_animation_seconds: float = 0.0,
    visual_hold_seconds: float = 0.0,
) -> float:
    """Calculate adaptive scene duration from measured audio + paddings + visual hold."""
    base = intro_padding_seconds + max(0.0, audio_duration_seconds) + outro_padding_seconds
    return round(max(base + visual_hold_seconds, min_animation_seconds, 0.5), 4)


def compile_scene_timeline(
    scene: VideoScene,
    artifact: AudioArtifact | None,
    *,
    video_start_seconds: float,
    intro_padding_seconds: float = 0.45,
    outro_padding_seconds: float = 0.65,
    visual_hold_seconds: float = 0.0,
    pronunciation: PronunciationNormalizer | None = None,
) -> SceneTimeline:
    """Compile a single synchronized SceneTimeline from a VideoScene and optional AudioArtifact."""
    audio_dur = (
        artifact.measured_duration_seconds
        if artifact and artifact.measured_duration_seconds is not None
        else 0.0
    )
    word_timings = artifact.word_timings if artifact else []
    min_anim = 0.0
    for cue in scene.animation_cues:
        if cue.duration_hint_ms:
            min_anim = max(min_anim, (cue.duration_hint_ms / 1000.0) + intro_padding_seconds)

    scene_dur = compute_adaptive_scene_duration(
        audio_dur,
        intro_padding_seconds=intro_padding_seconds,
        outro_padding_seconds=outro_padding_seconds,
        min_animation_seconds=min_anim,
        visual_hold_seconds=visual_hold_seconds,
    )

    cues, cue_warnings = resolve_animation_cues(
        scene.animation_cues,
        word_timings,
        intro_padding_seconds=intro_padding_seconds,
        audio_duration_seconds=audio_dur,
        scene_duration_seconds=scene_dur,
        pronunciation=pronunciation,
    )

    # Shift subtitles & mouth events to scene-local time (offset by intro_padding_seconds)
    # Preserve original narration text for displayed captions (HTTP, WSGI, API, URL, etc.)
    subtitles = build_subtitle_segments(
        word_timings,
        original_text=scene.full_narration_text,
        pronunciation=pronunciation,
        offset_seconds=intro_padding_seconds,
    )
    mouth_events = build_mouth_events(
        word_timings,
        total_duration_seconds=scene_dur,
        offset_seconds=intro_padding_seconds,
    )

    warnings = list(artifact.warnings if artifact else ["No synthesized audio artifact for scene."])
    warnings.extend(cue_warnings)

    return SceneTimeline(
        scene_id=scene.scene_id,
        chapter_id=scene.chapter_id,
        template=scene.template,
        title=scene.title,
        video_start_seconds=round(video_start_seconds, 4),
        video_end_seconds=round(video_start_seconds + scene_dur, 4),
        duration_seconds=scene_dur,
        intro_padding_seconds=intro_padding_seconds,
        outro_padding_seconds=outro_padding_seconds,
        visual_hold_seconds=visual_hold_seconds,
        audio_artifact_id=artifact.artifact_id if artifact else None,
        audio_path=artifact.audio_path if artifact else None,
        audio_offset_seconds=intro_padding_seconds,
        audio_duration_seconds=round(audio_dur, 4),
        timing_provenance=artifact.timing_provenance if artifact else "none",
        original_narration=scene.full_narration_text,
        spoken_narration=artifact.spoken_narration if artifact else scene.full_narration_text,
        character=scene.character,
        visual_elements=scene.visual_elements,
        word_timings=word_timings,
        subtitles=subtitles,
        mouth_events=mouth_events,
        animation_cues=cues,
        warnings=warnings,
    )


def compile_video_timeline(
    storyboard: VideoStoryboard,
    artifacts_by_scene: dict[str, AudioArtifact],
    *,
    voice_config: VoiceConfig,
    intro_padding_seconds: float = 0.45,
    outro_padding_seconds: float = 0.65,
    pronunciation: PronunciationNormalizer | None = None,
) -> VideoTimeline:
    """Compile cumulative adaptive ChapterTimelines, SceneTimelines, and global subtitles."""
    cursor = 0.0
    chapters_out: list[ChapterTimeline] = []
    scenes_out: list[SceneTimeline] = []
    global_subs = []
    all_warnings: list[str] = []
    missing_audio = 0

    for chapter in sorted(storyboard.chapters, key=lambda c: c.order):
        ch_start = cursor
        ch_scene_ids: list[str] = []
        for scene in chapter.scenes:
            artifact = artifacts_by_scene.get(scene.scene_id)
            if artifact is None or artifact.status != AudioStatus.COMPLETE:
                missing_audio += 1
            st = compile_scene_timeline(
                scene,
                artifact,
                video_start_seconds=cursor,
                intro_padding_seconds=intro_padding_seconds,
                outro_padding_seconds=outro_padding_seconds,
                pronunciation=pronunciation,
            )
            scenes_out.append(st)
            ch_scene_ids.append(st.scene_id)
            all_warnings.extend(st.warnings)

            # Build global video-time subtitles
            for seg in st.subtitles:
                global_subs.append(
                    seg.model_copy(
                        update={
                            "index": len(global_subs) + 1,
                            "start_seconds": round(cursor + seg.start_seconds, 4),
                            "end_seconds": round(cursor + seg.end_seconds, 4),
                        }
                    )
                )
            cursor = round(cursor + st.duration_seconds, 4)

        chapters_out.append(
            ChapterTimeline(
                chapter_id=chapter.chapter_id,
                order=chapter.order,
                title=chapter.title,
                video_start_seconds=round(ch_start, 4),
                video_end_seconds=round(cursor, 4),
                duration_seconds=round(cursor - ch_start, 4),
                scene_ids=ch_scene_ids,
            )
        )

    status = AudioStatus.COMPLETE
    if missing_audio and missing_audio < len(scenes_out):
        status = AudioStatus.PARTIAL
    elif missing_audio and len(scenes_out) > 0:
        status = AudioStatus.FAILED

    return VideoTimeline(
        storyboard_id=storyboard.storyboard_id,
        commit_sha=storyboard.commit_sha,
        title=storyboard.title,
        status=status,
        voice_config=voice_config,
        total_duration_seconds=round(cursor, 4),
        chapters=chapters_out,
        scenes=scenes_out,
        subtitles=global_subs,
        warnings=all_warnings,
        limitations=[
            "Mouth animation uses deterministic approximate heuristics, not phoneme-accurate lip-sync.",
            "Edge TTS is an online service with potential availability and rate limitations.",
        ],
    )
