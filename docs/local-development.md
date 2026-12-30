# Local development

Use the commands in the README. RepoSketch has a FastAPI backend on port
8010 and a Vite frontend on port 5173. The Vite proxy calls the backend.

For a developer demo without a real model call:

    npm --prefix renderer run demo

The generated HTML is under outputs/renderer-demo/composition and uses the same
composition code as real jobs.

## API keys

Open Settings in the web app and enter free-tier Groq and/or Gemini API keys.
A blank provider in BYOK mode is disabled, not silently replaced with a server
key. Credentials remain only in server memory. Clearing them restores the
environment configuration, and restarting clears runtime credentials.
Jobs paused after a restart require their original credential mode to resume.
Alternatively set GROQ_API_KEY and GEMINI_API_KEY in your private .env.

## Voiceover

Edge TTS supplies English narration and optional Hindi/multilingual voices.
For Gemini Achird Hinglish narration, use an unbilled Gemini key and local
Whisper base alignment. If your main Python cannot install Whisper, set
GEMINI_TTS_WHISPER_PYTHON to a Python installation with openai-whisper and
GEMINI_TTS_WHISPER_MODEL to a cached multilingual base.pt. The optional Docker
build includes these dependencies.

## CLI

    python -m backend.cli generate-video --repo https://github.com/psf/requests
    python -m backend.cli generate-video --repo https://github.com/psf/requests --narration-language hinglish
    python -m backend.cli generate-video --resume JOB_ID

The command line uses .env credentials and the same VideoOrchestrationService
as the web app. Avoid running the CLI and a web job simultaneously in the
same local workspace.

## Artifacts

Every successful job has outputs/jobs/JOB_ID/video/final.mp4 plus captions and
a manifest. Intermediate evidence, storyboard, audio, timeline and composition
files are saved next to it. Keep the data and outputs directories if you want
to preserve old videos and resume work.

## Tests

Run the Python and JavaScript tests from the root. These use mocked providers
and local files, and do not consume API quota.
