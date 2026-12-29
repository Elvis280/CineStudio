# End-to-End Video Orchestration (`docs/video-orchestration.md`)

Implemented in `backend/orchestration/pipeline.py`, `render_bridge.py`, `worker.py`, `backend/api/video_jobs.py`, and `backend/cli.py`.

## Single Command CLI
```powershell
python -m backend.cli generate-video --repo https://github.com/pallets/flask
```
Supported flags: `--character-style {stickman,detailed_mascot}`, `--voice`, `--output-dir`, `--resume JOB_ID`, `--strict-quality`, `--force-refresh`.

## 11-Stage Pipeline
1. `repository_ingestion` — validate GitHub URL, resolve/reuse commit-pinned `RepositoryProfile`.
2. `repository_intelligence` — classify repo, load/retrieve architecture, build/load `KnowledgeGraph`.
3. `evidence_retrieval` — load cached/fetched commit-pinned source excerpts with secret redaction and line verification.
4. `educational_planning` — generate global narrative thread, opening question, and chapter plan via `LLMRouter`.
5. `chapter_generation` — write chapters individually with bounded context and chapter-level checkpoints (`storyboard/chapters/{chapter_id}.json`).
6. `quality_evaluation` — evaluate grounding, factual accuracy, and educational depth. Critical failures block rendering; non-strict mode proceeds with explicit warnings.
7. `audio_synthesis` — synthesize per-scene narration with Edge TTS, capture `WordBoundary` timings, cache MP3s, pad transitions, merge `composition/narration.mp3`.
8. `timeline_compilation` — project timings back to original display text (`HTTP`, `WSGI`, `URL`, `API`), emit `final.srt` / `final.vtt` / `timeline.json`.
9. `composition_generation` — invoke existing Node.js `CompositionBuilder.js` (zero manually authored repo HTML).
10. `hyperframes_rendering` — render via HyperFrames CLI with subprocess cancellation support.
11. `final_verification` — verify `final.mp4` via FFprobe and persist `manifest.json`.
