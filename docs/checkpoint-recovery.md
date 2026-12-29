# Checkpoint Recovery & Locking (`docs/checkpoint-recovery.md`)

## Atomic Locking
`RepositoryDatabase.claim_video_job()` atomically sets `locked_by` and `status = 'running'` in SQLite so two workers cannot concurrently execute the same job. Cancelled jobs cannot be claimed.

## Restart Recovery
On FastAPI startup (`lifespan`), `VideoJobWorker.recover_interrupted()` calls `mark_interrupted_jobs_paused()`, converting any stale `running` job to `paused` and clearing its `locked_by` lock. Authoritative `status` and `locked_by` SQL columns are always synchronized on `get_video_job()` and `list_video_jobs()`.

## Stage & Chapter Checkpoints
- Each completed stage records its status, timestamps, metrics, and output file references in `video_job_stages`.
- Completed chapters persist individually under `storyboard/chapters/{chapter_id}.json` so a failure in Chapter 4 does not re-generate Chapters 1–3.
- Synthesized scene MP3s and `WordBoundary` JSON files are cached by SHA-256 fingerprint of `(voice, spoken_text)`.
- Resuming a job skips completed stages whose output files exist on disk unless `--force-refresh` is set.
