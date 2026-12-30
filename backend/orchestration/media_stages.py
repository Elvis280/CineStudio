"""Independent audio synthesis and rendering stages; the pipeline owns checkpoints and job status."""
from __future__ import annotations

import asyncio
import hashlib
import json
import math
import subprocess
import threading
from pathlib import Path
from typing import Any, Callable

from backend.audio.audio_processor import probe_audio_duration
from backend.audio.gemini_tts_provider import GeminiTTSProvider, CACHE_VERSION, group_scenes
from backend.audio.narration_cleaner import strip_inline_evidence_markers
from backend.audio.pronunciation import PronunciationNormalizer
from backend.audio.provider import AudioProvider
from backend.audio.subtitles import build_english_display_subtitles, build_subtitle_segments
from backend.audio.visemes import build_mouth_events
from backend.config import Settings
from backend.models.audio import VoiceConfig, WordTiming
from backend.models.narration import narration_rate, GEMINI_ACHIRD_VOICE
from backend.models.storyboard import VideoStoryboard
from backend.models.video_job import VideoGenerationJob
from backend.orchestration.render_bridge import render_with_hyperframes


async def synthesize_audio(
    *, job: VideoGenerationJob, job_dir: Path, storyboard: VideoStoryboard,
    settings: Settings, audio_provider: AudioProvider, force: bool,
    warnings: list[str], is_cancelled: Callable[[], bool],
    log: Callable[[str], None], write_json: Callable[[Path, Any], None],
) -> tuple[list[dict[str, Any]], float]:
    """Resume per-scene audio, align and pad it, then write the narration and metadata."""
    normalizer = PronunciationNormalizer()
    is_gemini = job.voice == GEMINI_ACHIRD_VOICE
    vcfg = VoiceConfig(provider="gemini_tts" if is_gemini else "edge_tts", voice=job.voice,
                       rate="+0%" if is_gemini else narration_rate(job.narration_language))
    audio_dir = job_dir / "audio"
    scene_audio_records = []
    concat_lines = []

    def scene_audio_paths(sc, spoken_text):
        audio_key = f"{job.voice}|{spoken_text}"
        if vcfg.rate != "+0%":
            audio_key = f"{job.voice}|{vcfg.rate}|{spoken_text}"
        if is_gemini:
            audio_key = f"{CACHE_VERSION}|{audio_key}"
        ck = hashlib.sha256(audio_key.encode("utf-8")).hexdigest()[:16]
        ext = "wav" if is_gemini else "mp3"
        raw = audio_dir / f"{sc.scene_id}_{ck}.{ext}"
        pad = audio_dir / f"{sc.scene_id}_{ck}_{round(sc.intro_padding_seconds*1000)}_{round(sc.outro_padding_seconds*1000)}_pad.mp3"
        words = audio_dir / f"{sc.scene_id}_{ck}_words.json"
        return raw, pad, words

    def valid_scene_audio(raw: Path, words: Path) -> bool:
        if not raw.is_file() or not words.is_file():
            return False
        try:
            if raw.stat().st_size <= 0:
                return False
            items = json.loads(words.read_text(encoding="utf-8"))
            if not isinstance(items, list) or not items:
                return False
            timings = [WordTiming.model_validate(w) for w in items]
            if any(not math.isfinite(t.start_seconds) or not math.isfinite(t.end_seconds)
                   or t.end_seconds < t.start_seconds for t in timings):
                return False
            probe_audio_duration(raw)
            return True
        except (FileNotFoundError, ValueError, TypeError, RuntimeError, subprocess.SubprocessError):
            # A partial/corrupt checkpoint is regenerated; storage permission errors still propagate.
            return False

    prepared = []
    for chapter in storyboard.chapters:
        for scene in chapter.scenes:
            spoken = strip_inline_evidence_markers(scene.full_spoken_narration_text.strip())
            norm = normalizer.normalize(spoken)
            prepared.append((chapter, scene, norm, *scene_audio_paths(scene, norm.spoken_text)))

    if is_gemini:
        # Batch only uncached scenes to stay inside the free daily quota.
        gemini = GeminiTTSProvider(settings)
        pending = []
        for _, _, norm, raw, _, words in prepared:
            if force or not valid_scene_audio(raw, words):
                pending.append(((raw, words), norm.spoken_text))
        groups = group_scenes(pending)
        for i, group in enumerate(groups):
            if is_cancelled():
                raise asyncio.CancelledError()
            log(f"[audio_synthesis] Gemini batch {i+1}/{len(groups)}; aligning locally with Whisper")
            results = await gemini.synthesize_batch([text for _, text in group], vcfg)
            for ((raw, words), _), result in zip(group, results, strict=True):
                raw.write_bytes(result.audio_bytes)
                write_json(words, [w.model_dump(mode="json") for w in result.word_timings])
            warnings.extend(w for result in results for w in result.warnings)

    else:
        # Edge's free endpoint can reject concurrent speech requests.
        # Save each completed scene independently and resume only missing audio.
        for _, sc, norm, raw, _, words in prepared:
            if is_cancelled():
                raise asyncio.CancelledError()
            if force or not valid_scene_audio(raw, words):
                log(f"[audio_synthesis] generating Edge narration for {sc.scene_id}")
                synth = await audio_provider.synthesize(norm.spoken_text, vcfg, timeout_seconds=90.0)
                raw.write_bytes(synth.audio_bytes)
                write_json(words, [w.model_dump(mode="json") for w in synth.word_timings])
                warnings.extend(synth.warnings)

    # Let the approved content and the selected voice determine duration.
    # Retain real provider timings; never speed up or cut scenes to hit a clock target.
    for ch, sc, norm, raw_audio, pad_mp3, words_file in prepared:
        if is_cancelled():
            raise asyncio.CancelledError()
        intro_pad, outro_pad = sc.intro_padding_seconds, sc.outro_padding_seconds
        display_text = strip_inline_evidence_markers(sc.full_narration_text.strip())
        orig_text = strip_inline_evidence_markers(sc.full_spoken_narration_text.strip())
        if not raw_audio.is_file() or not words_file.is_file():
            raise RuntimeError(f"Missing audio checkpoint for {sc.scene_id}; resume to regenerate it.")
        w_list = json.loads(words_file.read_text(encoding="utf-8"))
        word_timings = [WordTiming.model_validate(w) for w in w_list]
        if not word_timings:
            raise RuntimeError(f"Missing word timing for {sc.scene_id}; resume to regenerate it.")

        raw_dur = probe_audio_duration(raw_audio)
        expected_duration = intro_pad + raw_dur + outro_pad
        valid_padding = False
        if pad_mp3.is_file() and not force:
            try:
                valid_padding = abs(probe_audio_duration(pad_mp3) - expected_duration) < 0.3
            except (FileNotFoundError, ValueError, RuntimeError, subprocess.SubprocessError):
                pass
        if not valid_padding:
            subprocess.run(
                [
                    "ffmpeg", "-y", "-v", "error", "-i", str(raw_audio),
                    "-af", f"adelay={int(intro_pad * 1000)}|{int(intro_pad * 1000)},apad=pad_dur={outro_pad}",
                    "-t", f"{intro_pad + raw_dur + outro_pad:.3f}",
                    "-c:a", "libmp3lame", "-b:a", "128k", str(pad_mp3),
                ],
                check=True, timeout=300,
            )
        scene_dur = probe_audio_duration(pad_mp3)
        spoken_subs = build_subtitle_segments(word_timings, original_text=orig_text, pronunciation=normalizer, offset_seconds=intro_pad)
        subs=build_english_display_subtitles(word_timings,sc.narration,pronunciation=normalizer,offset_seconds=intro_pad) if job.narration_language=="hinglish" else spoken_subs
        concat_lines.append(f"file '{pad_mp3.as_posix()}'")
        scene_audio_records.append({
            "scene_id": sc.scene_id,
            "chapter_id": ch.chapter_id,
            "template": sc.template.value,
            "title": sc.title,
            "original_narration": display_text,
            "spoken_narration": orig_text,
            "spoken_subtitles": [s.model_dump(mode="json") for s in spoken_subs],
            "audio_duration_seconds": round(raw_dur, 3),
            "scene_duration_seconds": round(scene_dur, 3),
            "subtitles": [s.model_dump(mode="json") for s in subs],
            "voice_provider": vcfg.provider,
            "word_timings": [{"word":w.word,"start_seconds":round(w.start_seconds+intro_pad,4),"end_seconds":round(w.end_seconds+intro_pad,4),"provenance":w.provenance.value} for w in word_timings],
            "mouth_events":[m.model_dump(mode="json") for m in build_mouth_events(word_timings,total_duration_seconds=scene_dur,offset_seconds=intro_pad)],
        })

    concat_txt = audio_dir / "concat.txt"
    concat_txt.write_text("\n".join(concat_lines) + "\n", encoding="utf-8")
    merged_mp3 = job_dir / "composition" / "narration.mp3"
    merged_mp3.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c:a", "libmp3lame", "-b:a", "128k", str(merged_mp3)],
        check=True, timeout=600,
    )
    total_audio_dur = probe_audio_duration(merged_mp3)
    write_json(audio_dir / "audio_records.json", scene_audio_records)
    return scene_audio_records, total_audio_dur


async def render_video(
    comp_dir: Path, final_mp4: Path, *, is_cancelled: Callable[[], bool],
) -> float:
    """Await HyperFrames while stopping the subprocess tree on task cancellation."""
    stop_render = threading.Event()
    rendering=asyncio.create_task(asyncio.to_thread(
        render_with_hyperframes, comp_dir=comp_dir, output_mp4=final_mp4,
        is_cancelled=lambda: stop_render.is_set() or is_cancelled(),
    ))
    try:
        return await asyncio.shield(rendering)
    except asyncio.CancelledError:
        stop_render.set()
        try:
            await rendering
        except Exception:
            pass
        raise
