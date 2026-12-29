# Persistent Video Generation Jobs (`docs/generation-jobs.md`)

## API Endpoints (`backend/api/video_jobs.py`)
- `POST /api/videos/jobs` — create & enqueue a job (returns `202 Accepted` with `job_id` immediately).
- `GET /api/videos/jobs` — list persisted jobs.
- `GET /api/videos/jobs/{job_id}` — inspect job status, warnings, and error metadata.
- `GET /api/videos/jobs/{job_id}/progress` — stage-by-stage progress percentage and timings.
- `POST /api/videos/jobs/{job_id}/cancel` — mark cancelled and terminate active subprocess work.
- `POST /api/videos/jobs/{job_id}/resume` — resume a failed/paused job from its latest completed stage checkpoint.
- `GET /api/videos/jobs/{job_id}/artifacts` — list validated job-owned artifacts.
- `GET /api/videos/jobs/{job_id}/video` — stream `video/final.mp4` safely (path-traversal protected).

## Job States
`queued`, `running`, `paused`, `completed`, `completed_with_warnings`, `failed`, `cancelled`.

## Artifact Layout
```text
outputs/jobs/{job_id}/
  manifest.json
  repository/profile.json
  architecture/{intelligence.json, architecture.json}
  evidence/evidence.json
  storyboard/{plan.json, storyboard.json, narration.md, quality_report.json, provider_usage.json, chapters/*.json}
  audio/{scene_mp3s, words.json, concat.txt}
  timeline/timeline.json
  composition/{index.html, composition_manifest.json, narration.mp3, gsap.min.js, assets/}
  video/{final.mp4, final.srt, final.vtt}
```
