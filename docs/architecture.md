# How RepoSketch works

## The problem

A repository can have hundreds of files, but a newcomer needs a coherent mental
model before reading individual modules. RepoSketch turns a repository URL into
an educational video. Instead of asking an LLM to explain the entire codebase
blindly, it supplies bounded evidence and a structured visual plan.

## Six conceptual steps

| Step | Actual code | Result |
| --- | --- | --- |
| 1. Ingest | services/repository_service.py, ingestion/, analysis/ | Commit-pinned repository profile, file list, technologies |
| 2. Understand | architecture/, graph/, intelligence/semantic_analysis.py | GitDiagram groups/connections, knowledge graph, selected source excerpts |
| 3. Write & direct | intelligence/router.py, prompts.py, overview_schemas.py, orchestration/curriculum.py | Validated chapter plan, narration, visual beats, diagram tour |
| 4. Speak | orchestration/localization.py, audio/ | English or Hinglish speech with word timings, captions, visemes |
| 5. Animate | orchestration/pipeline.py, renderer/src/engine/CompositionBuilder.js | Scene timeline, local SVG/GSAP video composition |
| 6. Render | orchestration/render_bridge.py, HyperFrames, FFmpeg | Actual 1080p MP4, VTT/SRT, manifest and previews |

A single job runner coordinates these steps. Internally it separates ingestion,
intelligence, evidence, planning, chapter generation, quality checks, synthesis,
timeline, composition, rendering and final verification so a failed stage can
resume without redoing completed generation.

## Important implementation choices

### Why GitDiagram and a knowledge graph?

GitDiagram supplies the high-level architecture. The knowledge graph connects
components, files, technologies and static symbols from the exact repository
version that we indexed. A graph is easier to traverse and animate than a
single long string. Source snippets support concrete claims; static code
relationships must not be presented as verified runtime observations.

### Why multiple LLM providers?

Planning and visual direction primarily use Groq; narration and Hinglish
translation primarily use Gemini, with configured allowlisted fallbacks.
Provider JSON output is validated using Pydantic. The code never asks the model
to generate executable HTML or JavaScript. Instead the renderer handles the
actual visuals from structured data.

Both keys may be provided in Settings (BYOK). No user key is written into the
job database or returned by the API. The old aggregate request cap is removed;
provider minute/day limits, free-model restrictions, response caching and bounded retries protect the real providers. The local configurable token ceiling is 100,000; it is not a provider quota or billing limit. The flow pauses or reports a clear error if quota
is exhausted rather than using paid models or inventing narration.

### Why SVG, GSAP and local timing?

A procedural stickman and reusable diagrams avoid buying images for every
scene. A scene consists of a visual template, narration, and timestamped
animation instructions. Word-boundary timestamps or local Whisper alignment
sync the mouth, gestures, nodes and arrows with the narration. FFprobe measures
the audio so the video timeline reflects real speech, not guessed duration.
Hinglish changes only speech; English display text and captions retain their
original meaning. Architecture narration is written in compact component batches with the original diagram's relationships, matching source excerpts and static symbol evidence. Technology narration selects up to six meaningful tools and explains their project-specific roles, rather than reading detected dependencies. The diagram nodes and highlight targets remain deterministic. The video follows measured narration length, without a fixed
runtime target, forced tempo changes, or duration-based scene removal. The
existing chapter, source-evidence and technology limits bound the content.

### Why SQLite?

This is a small local project. SQLite stores only completed video records.
Unfinished jobs have atomic JSON checkpoints in `data/reposketch.checkpoints/`;
the output folder preserves stage artifacts, including the pinned profile,
knowledge graph, storyboard, audio and composition. Interrupted work is paused
after restart and can resume after restoring the original provider credentials.
The in-memory repository, architecture, graph, screenshot and semantic caches
are bounded; completed jobs are released from memory. The Library supports
deleting idle jobs and removes missing-video entries. Gemini speech quota
reservations survive restarts in a separate locked JSON ledger, not a second
SQLite database. No external database, Redis or billing platform is required.

## Architecture source

GitDiagram provides the architecture shown in the video. The source-derived
knowledge graph remains useful for collecting evidence and understanding
components, but is not used to generate a substitute architecture diagram.

## Diagram preview before video generation

The web workflow starts by preparing a diagram. If GitDiagram has no stored
artifact, the job pauses before text LLM calls. **Generate Diagram** opens
the public GitDiagram repository page in the user's browser tab and checks its
read-only MCP endpoint for a saved artifact. GitDiagram sends a CSP
`frame-ancestors 'none'` policy, so embedding the external page in an iframe
is not permitted. No backend browser generation service or proxy is used.
The browser checks at five-second intervals for up to one minute, bypassing negative
cache entries. The user may also check manually. Generation cannot proceed without a usable GitDiagram.
The selected diagram is rendered by our own SVG renderer and persisted in the
job's architecture folder. **Generate Video** requires explicit approval after
the preview.

## Where asynchronous work helps

Independent GitHub language, README and tree requests run concurrently. Static
source retrieval uses waves of at most four reads under a shared byte/time
budget. Edge narration scenes are generated sequentially with bounded retries and saved
individually so an overloaded voice can resume without redoing finished speech. Gemini speech batches and dependent LLM stages remain
sequential to respect free-tier quotas and narrative context.

## How errors are handled

The pipeline records a safe message, failed stage, recovery hint and whether
the user can resume. Provider output failures try the configured free fallback;
quota exhaustion pauses the job. Missing repositories require a corrected URL,
while network, speech and render errors can be retried. Completed checkpoints
and quota ledgers are never reset by error handling. An unexpected setup failure
is caught by the background worker, and frontend connection errors retain the
last known status and allow retry. See `backend/orchestration/errors.py`.

## Explain it in an interview

"I built RepoSketch to make unfamiliar GitHub repositories easier to understand.
It indexes a specified commit, gathers architecture and source evidence, and
routes structured tasks to Groq and Gemini. The AI produces the script and visual
instructions, not animation code. I convert speech timings into a deterministic
timeline, use a procedural SVG presenter and GSAP to animate the real architecture,
and render an MP4 with HyperFrames. The hard parts are grounding the narration,
keeping it within free quotas, and synchronizing the visuals to the voice."

To demonstrate it, show Generate, the architecture sequence in a rendered video,
the source evidence/transcript, and the job stage files. Do not claim that an
architecture inferred from static source is a runtime trace.


## Error recovery

Each generation stage writes a checkpoint. Audio synthesis and rendering live in media_stages.py; pipeline.py coordinates their stage transitions. Known failures are reported with a safe
error category, a concise next action and whether the same job can resume. A missing
GitDiagram is distinct from an unavailable service. Temporary provider failures
pause without discarding successful requests; a local token-budget pause can be
resumed after updating the configuration. Invalid or private repository URLs are
rejected before source retrieval. Narration resumes from valid audio and timing
files, while a failed final verification invalidates the render checkpoint only.

The frontend displays connection/HTTP errors, retains the last known progress,
retries transient reads (not duplicate generation requests), and prevents playback
of incomplete MP4 files. Provider credentials and arbitrary upstream response
bodies are not exposed in error messages.
