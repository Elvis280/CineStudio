# RepoSketch — Audio Synthesis Engine (`docs/audio-engine.md`)

Milestone 5 connects RepoSketch's validated storyboards and VIsEl vector mascot to real **Edge TTS** narration, word-boundary extraction, pronunciation preprocessing, SQLite audio caching, subtitles, and approximate mouth-event scheduling.

## Architecture

| Module | Responsibility |
|---|---|
| `backend/audio/provider.py` | `AudioProvider` and optional `AlignmentProvider` (Whisper fallback) ABCs, `SynthesisResult`, `TTSProviderError`. |
| `backend/audio/edge_tts_provider.py` | Async `edge-tts` (`7.4.3`) adapter using `boundary="WordBoundary"` with bounded retries and timeouts. |
| `backend/audio/pronunciation.py` | Configurable technical-term pronunciation dictionary (`API`, `SQL`, `HTTP`, `HTTPS`, `JSON`, `GitHub`, `WSGI`, `ASGI`, `PostgreSQL`, `NumPy`, `PyTorch`, etc.) returning exact `PronunciationMapping` spans. |
| `backend/audio/audio_processor.py` | FFprobe duration measurement (`probe_audio_duration`), stream inspection (`probe_media_streams`), and path-traversal-safe cache paths (`safe_audio_path`). |
| `backend/audio/timing.py` | Word-boundary sorting, clamping against measured duration, and contiguous `SpeechInterval` extraction. |
| `backend/audio/subtitles.py` | Phrase-level subtitle segmentation + SRT, WebVTT, and JSON caption exporters. |
| `backend/audio/visemes.py` | Deterministic approximate mouth-event scheduler (`approximate_heuristic`), returning to `rest` during silence. |
| `backend/audio/synchronization.py` | Phrase-to-timestamp cue resolution, adaptive scene durations, and cumulative `VideoTimeline` compiler. |
| `backend/audio/audio_service.py` | Orchestrator with SHA-256 cache fingerprinting, SQLite persistence, partial failures, and failed-scene-only retry. |

## Configuration (`.env`)

```env
AUDIO_PROVIDER=edge_tts
TTS_VOICE=en-US-ChristopherNeural
TTS_RATE=+0%
TTS_PITCH=+0Hz
TTS_VOLUME=+0%
TTS_TIMEOUT_SECONDS=45
TTS_MAX_RETRIES=2
AUDIO_CACHE_DIR=data/audio_cache
SCENE_INTRO_PADDING_SECONDS=0.45
SCENE_OUTRO_PADDING_SECONDS=0.65
```

> `en-US-ChristopherNeural` is a **temporary default** for integration testing until you review the generated audition samples under `outputs/voice_samples/`.

## API Endpoints

- `POST /api/storyboards/{storyboard_id}/audio` — synthesize narration & compile timeline (supports `retry_failed_only` and `force_refresh`).
- `GET /api/storyboards/{storyboard_id}/audio` — retrieve audio synthesis status, failed scene IDs, and artifact metadata.
- `GET /api/storyboards/{storyboard_id}/timeline` — retrieve the compiled adaptive `VideoTimeline`.
- `GET /api/storyboards/{storyboard_id}/scenes/{scene_id}/timing` — retrieve a single resolved `SceneTimeline`.

## Known Limitations

- **Edge TTS availability:** Edge TTS is an online service without guaranteed unlimited throughput; rate limits or transient outages are retried boundedly and recorded as `partial`/`failed` artifacts.
- **Approximate lip-sync:** Mouth events are deterministic character-cluster heuristics mapped to compatible mouth shapes — **not** phoneme-accurate lip-sync.
- **Whisper fallback:** `AlignmentProvider` is defined as an optional interface; Whisper is not installed or required in Milestone 5.
