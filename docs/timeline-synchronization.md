# RepoSketch — Timeline Synchronization (`docs/timeline-synchronization.md`)

## Adaptive Scene Duration

Scene length is **never** estimated from word count or fixed in advance. For every scene:

```text
scene_duration = max(
    intro_padding_seconds + measured_audio_duration_seconds + outro_padding_seconds + visual_hold_seconds,
    min_animation_seconds,
    0.5
)
```

`measured_audio_duration_seconds` is probed directly via `ffprobe` on the synthesized audio file. Chapter and global video offsets accumulate deterministically across chapters and scenes.

## Phrase-to-Timestamp Resolution

`resolve_animation_cues` maps storyboard `AnimationCue` records onto scene-local seconds:

1. **Explicit scene events:** `scene_start` (`0.0s`), `scene_end` (`scene_duration - duration`), and `after_previous`.
2. **Phrase triggers:** Lowercase alphanumeric tokenization (case-insensitive, punctuation-stripped), supporting multi-word phrases and repeated-phrase `occurrence_index`.
3. **Pronunciation fallback:** If the raw phrase does not match Edge TTS `WordBoundary` tokens (e.g., `"HTTP APIs"` spoken as `"H T T P A P I's"`), the resolver checks the normalized spoken form from `PronunciationNormalizer`.
4. **Unresolved cues:** Missing or out-of-range phrases are never assigned arbitrary timestamps — they return `resolved_time_seconds: null`, `resolution_method: "unresolved"`, and an actionable warning.

## Subtitle & Mouth Event Synchronization

- **Subtitles:** Phrase-level segments (sentence breaks, pause gaps `≥ 0.45s`, max `44` chars / `9` words / `4.2s`) shifted by `intro_padding_seconds` for scene-local captions and cumulative `video_start_seconds` for global SRT/WebVTT exports.
- **Mouth events:** Deterministic heuristic viseme states offset by `intro_padding_seconds`, returning to `rest` during silence gaps `≥ 0.22s` and after the final word.

## Rendering Command

```powershell
npx --yes hyperframes@0.10.80 render renderer -c compositions/narrated-demo/index.html -o outputs/narrated_demo.mp4
```

Outputs generated for the Milestone 5 demonstration:
- `outputs/narrated_demo.mp4` (`1920×1080`, `30 fps`, H.264 + AAC 48 kHz stereo)
- `outputs/narrated_demo.srt`
- `outputs/narrated_demo.vtt`
- `outputs/narrated_demo_timeline.json`
