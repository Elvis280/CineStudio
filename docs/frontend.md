# RepoSketch Frontend (`docs/frontend.md`)

Local MVP built with **React 18**, **TypeScript**, **Vite 6**, **React Router**, **Lucide Icons**, and native HTML5 video playback (`frontend/`). Zero external CDNs.

## Pages
- **`/` (`HomePage.tsx`):** RepoSketch branding, public GitHub URL input with strict client-side validation, duplicate-submit protection, optional advanced settings (`character_style`, narration `voice`, `strict_quality`), active/interrupted jobs, and recent videos.
- **`/library` (`LibraryPage.tsx`):** Searchable, filterable list (`All`, `Completed`, `Active`, `Failed`) of persisted SQLite jobs using real preview thumbnails.
- **`/jobs/:jobId` (`JobProgressPage.tsx`):** Live 11-stage progress view polling `/api/videos/jobs/{job_id}/progress` with indeterminate spinner on the active stage (no fake percentage progress), timings, warnings, cancel/resume actions, and **Open video** action on completion.
- **`/videos/:jobId` (`WatchPage.tsx`):** Native HTML5 `<video>` with HTTP `206 Partial Content` byte-range seeking, playback speed selector, WebVTT captions, MP4 download, GitHub/commit links, real compiled chapter navigation, **Transcript** (search + copy + chapter jump), **Architecture** (sanitized component explorer with `version_status` provenance), and **Source & evidence** (commit-pinned GitHub file links & excerpts).
