# RepoSketch

Turn a public GitHub repository into a narrated, animated explainer video. The
project explains what the repository does, follows its architecture and user
flow through connected components, and describes why its technologies are used.

RepoSketch is a local-first AI portfolio project, not a public multi-user SaaS.

## What it does

- Indexes a public repository at a pinned commit and detects its stack.
- Uses GitDiagram and a source-derived knowledge graph to understand architecture.
- Routes evidence-grounded planning, scriptwriting and visual direction through
  Groq and Gemini's configured free models.
- Generates English or Hinglish narration with English captions and visuals.
- Uses one procedural SVG stickman, animated diagrams and reusable doodles to
  make the explanation visual rather than a slideshow.
- Compiles timing into an HTML/GSAP composition and renders a 1080p MP4 using
  HyperFrames and FFmpeg. The approved curriculum and natural narration determine
  the video duration, with concise content limits rather than a fixed runtime.

## Architecture at a glance

    GitHub URL + audio language
        -> FastAPI background video job
        -> GitHub index + GitDiagram + source knowledge graph
        -> User reviews diagram and approves video
        -> Groq/Gemini chapter plan, source-grounded component/technology narration and visual instructions
        -> Edge TTS or Gemini Achird + audio alignment
        -> SVG/GSAP composition + HyperFrames + FFmpeg
        -> MP4, captions and evidence in the local video library

The browser and command line both use the same video pipeline; there is no
second storyboard or audio generation service.

## Run locally

Requirements: Python 3.12+, Node.js 22, FFmpeg/FFprobe, and a browser supported by
HyperFrames.

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
npm --prefix renderer ci
npm --prefix frontend ci
Copy-Item .env.example .env
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8010
```

In a second terminal:

```powershell
npm --prefix frontend run dev
```

Open http://127.0.0.1:5173, click **Get Started**, then enter your free Groq and/or Gemini
API keys in the setup popup. The Generate key links open Groq Console and Google AI Studio.
You can also change your keys from Settings. They stay in server memory and must be re-entered after a restart.
Alternatively supply keys through .env. Gemini Achird uses the local Whisper
alignment model; see [local setup](docs/local-development.md). Saving keys does
not itself make API calls. Provider billing eligibility must be confirmed by you.

Paste a repository URL, choose narration, and click **Prepare diagram**. If GitDiagram
needs generation, open its tab and let RepoSketch check for the saved diagram.
GitDiagram is required, with no source-generated substitute. Review the preview, then click **Generate Video**.

There is no aggregate per-video request-count cap; actual provider rate/daily
quotas, token limits and bounded retries remain in place.

## Code map

| Folder | Responsibility |
| --- | --- |
| backend/api | HTTP routes: video jobs, keys, supporting analysis |
| backend/ingestion, analysis, architecture, graph | Repository indexing and relationships |
| backend/intelligence | Evidence, prompts, typed responses, provider routing |
| backend/orchestration | Resumable workflow; media_stages.py handles audio and rendering |
| backend/audio | TTS, word alignment, captions and mouth timing |
| renderer/src | Single procedural stickman and HTML/GSAP visual composition |
| frontend/src | Generate, progress (with resume/cancel/delete), library (with delete), watch, and settings |
| data, outputs/jobs | Minimal SQLite (`generated_videos` table only for finished videos), generated MP4/caption artifacts, and optional speech quota ledger. Active jobs, repo indexes, graphs, quotas, and LLM caches live in session memory |

Start with [the architecture walkthrough](docs/architecture.md) for an interview
explanation, then read backend/orchestration/pipeline.py and follow its stages.
The actual prompts and output schemas are in backend/intelligence/prompts.py and
overview_schemas.py.

## Test

```powershell
python -m pytest -q
node --test renderer/tests/*.test.mjs frontend/tests/*.test.mjs
npm --prefix frontend run build
npm --prefix renderer run demo
```

Tests use fake provider responses (`158` Python tests, `30` JS tests), so the suite does not consume free API quota.
For a one-container deployment, run `docker compose up --build -d` (build locally) or `docker compose -f compose.release.yaml up -d` (prebuilt `elvis028/reposketch:1.0.0` image). See the [Docker deployment guide](docs/deployment.md) for ports, configuration and persistent volumes.

## Scope and limitations

GitDiagram relationships and static code analysis are not proof of runtime
execution. Some large or unsupported repositories need an overview rather than
a full explanation of every file. Rendering time depends on the computer.
Exact free-tier limits are provider/account-specific. BYOK is for one private
workspace; do not expose it as an unauthenticated public key service.
