# Docker deployment

RepoSketch is a local-first, single-workspace project. The Docker image contains
the bundled React site, FastAPI, Node, Chromium, HyperFrames, FFmpeg and the
optional multilingual Whisper model. There is one container and one background
render worker; no separate frontend server, database service or paid AI model
is needed.

## Start

Install Docker Engine or Docker Desktop with Compose v2. From the repo root:

    docker compose up --build -d

Open http://127.0.0.1:8010 and enter your free-tier Groq and/or Gemini keys
through the Get Started popup. No .env file is required for this workflow.
If port 8010 is already in use (for example, the local dev server), use:

    # PowerShell
    $env:REPOSKETCH_PORT = "8011"
    docker compose up --build -d

or on Linux/macOS:

    REPOSKETCH_PORT=8011 docker compose up --build -d

Open the corresponding localhost URL. You can also supply environment
configuration in a private .env copied from .env.example; never commit it.

## Check and stop

    docker compose ps
    docker compose logs -f reposketch

The service health check is /health. Allow time for the first image build and
the first render. The full image includes CPU-only Whisper, so allow several GB
of disk space and sufficient RAM/CPU for Chromium, FFmpeg and speech alignment.
1080p rendering is resource-intensive and can take many minutes.

To stop without deleting your videos and database:

    docker compose down

The named reposketch_data and reposketch_outputs volumes retain finished video records,
unfinished-job checkpoints, the Gemini speech quota ledger and generated videos
across container recreation. Repository and response caches are bounded session memory.
Avoid "docker compose down -v" unless you intentionally want to erase data.
The Docker volumes are separate from the native local data/outputs folders.

For an Edge-only smaller image, set WITH_GEMINI_TTS=false at build time; do not
choose the Gemini Achird voice in that image. The default build supports both
English and Hinglish. BYOK credentials are memory-only; re-enter them following
a restart. The actual provider quota limits remain in effect.

## Private access over a network

The default published port binds to 127.0.0.1. The local Docker flag allows the key dialog through that private Docker bridge. Do not use it with an externally exposed port. For a remote Docker host, keep
the container private and use a TLS reverse proxy or SSH tunnel. For a
TLS-exposed single-owner workspace, configure a strong REPOSKETCH_ACCESS_TOKEN,
REPOSKETCH_SECURE_COOKIE=true and REPOSKETCH_PUBLIC_DEPLOYMENT=true in .env.
If using server API credentials, set REPOSKETCH_FREE_TIER_CONFIRMED=true only
after confirming the actual accounts are on unbilled free tiers. Do not expose
this single-workspace BYOK system as a public multi-user service.

The image excludes .env, generated MP4s, the local database, caches and
node_modules from the build context. No user API key is baked into it.
