# syntax=docker/dockerfile:1
FROM node:22-bookworm AS frontend
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM node:22-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PATH="/opt/venv/bin:$PATH" \
    PLAYWRIGHT_BROWSERS_PATH=/opt/playwright \
    GEMINI_TTS_WHISPER_PYTHON=/opt/venv/bin/python \
    GEMINI_TTS_WHISPER_MODEL=/opt/whisper/base.pt \
    REPOSKETCH_HYPERFRAMES_BIN=/usr/local/bin/hyperframes \
    REPOSKETCH_RENDER_SOFTWARE=true
WORKDIR /app
RUN apt-get update && apt-get install --no-install-recommends -y python3 python3-venv ffmpeg ca-certificates fonts-noto-core libgomp1 \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt ./
RUN python3 -m venv /opt/venv && pip install --no-cache-dir -r requirements.txt \
    && python -m playwright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/*
# CPU-only Whisper is needed for free-tier Gemini narration and is installed once.
# Keep it separate so an Edge-only deployment can choose a smaller build.
ARG WITH_GEMINI_TTS=true
RUN if [ "$WITH_GEMINI_TTS" = true ]; then \
      mkdir -p /opt/whisper && \
      pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch && \
      pip install --no-cache-dir openai-whisper==20250625 && \
      python -c "import whisper; whisper.load_model('base', device='cpu', download_root='/opt/whisper')"; \
    fi
RUN npm install --global --no-audit --no-fund hyperframes@0.10.80
# Install the pinned browser before copying project code, so code-only updates reuse it.
USER node
WORKDIR /home/node
RUN hyperframes browser ensure
USER root
WORKDIR /app
# Avoid the old Jinja version that CPU-wheel indexes may select.
RUN if [ "$WITH_GEMINI_TTS" = true ]; then pip install --no-cache-dir "Jinja2>=3.1.6"; fi
COPY backend/ backend/
COPY config/ config/
COPY renderer/package.json renderer/package-lock.json renderer/
RUN npm --prefix renderer ci --omit=dev --no-audit --no-fund
COPY renderer/ renderer/
COPY --from=frontend /app/frontend/dist frontend/dist
RUN mkdir -p data outputs && chown -R node:node /app \
    && chmod a+rx /opt/playwright /opt/venv \
    && if [ -d /opt/whisper ]; then chmod a+rx /opt/whisper && chmod a+r /opt/whisper/base.pt; fi
USER node
EXPOSE 8010
ENV REPOSKETCH_SERVE_FRONTEND=true DATABASE_PATH=/app/data/reposketch.db
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8010/health',timeout=4)"
CMD ["python", "-m", "uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8010", "--workers", "1"]
