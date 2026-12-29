"""FastAPI application entrypoint for RepoSketch."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.api.architecture import router as architecture_router
from backend.api.audio import router as audio_router
from backend.api.capture import router as capture_router
from backend.api.generation import router as generation_router
from backend.api.repositories import router as repositories_router
from backend.api.video_jobs import repo_videos_router, router as video_jobs_router
from backend.architecture.architecture_service import ArchitectureService
from backend.audio.audio_service import AudioService
from backend.audio.provider import AudioProvider
from backend.capture.capture_service import ScreenshotCaptureService
from backend.capture.playwright_capture import PlaywrightCaptureBackend
from backend.orchestration.pipeline import VideoOrchestrationService
from backend.orchestration.worker import VideoJobWorker
from backend.config import Settings, get_settings
from backend.graph.builder import KnowledgeGraphBuilder
from backend.intelligence.generation_service import GenerationService
from backend.intelligence.provider import LLMProvider
from backend.models.repository import HealthResponse
from backend.services.repository_service import RepositoryService
from backend.storage.database import RepositoryDatabase


def create_app(
    *,
    settings: Settings | None = None,
    github_transport: httpx.AsyncBaseTransport | None = None,
    gitdiagram_transport: httpx.AsyncBaseTransport | None = None,
    llm_transport: httpx.AsyncBaseTransport | None = None,
    llm_provider: LLMProvider | None = None,
    audio_provider: AudioProvider | None = None,
    capture_backend: PlaywrightCaptureBackend | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application."""
    app_settings = settings or get_settings()
    database = RepositoryDatabase(app_settings.database_path)
    service = RepositoryService(
        app_settings,
        database,
        github_transport=github_transport,
    )
    arch_service = ArchitectureService(
        app_settings,
        database,
        transport=gitdiagram_transport,
    )
    graph_builder = KnowledgeGraphBuilder(app_settings)
    generation_service = GenerationService(
        app_settings,
        database,
        github_transport=github_transport,
        llm_transport=llm_transport,
        llm_provider=llm_provider,
    )
    audio_service = AudioService(
        app_settings,
        database,
        provider=audio_provider,
    )
    capture_service = ScreenshotCaptureService(
        app_settings,
        database,
        backend=capture_backend,
    )
    video_orchestration = VideoOrchestrationService(
        app_settings,
        database,
        audio_provider=audio_provider,
    )
    video_worker = VideoJobWorker(video_orchestration, max_concurrency=1)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        database.initialize()
        video_worker.recover_interrupted()
        yield

    app = FastAPI(
        title="RepoSketch Backend API",
        description=(
            "Repository ingestion, deterministic technology detection, GitDiagram "
            "integration, persistent knowledge graph, and evidence-grounded storyboard generation."
        ),
        version="0.3.0",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.settings = app_settings
    app.state.database = database
    app.state.repository_service = service
    app.state.architecture_service = arch_service
    app.state.graph_builder = graph_builder
    app.state.generation_service = generation_service
    app.state.audio_service = audio_service
    app.state.capture_service = capture_service
    app.state.video_orchestration = video_orchestration
    app.state.video_worker = video_worker

    @app.get("/health", response_model=HealthResponse, tags=["health"])
    async def health() -> HealthResponse:
        return HealthResponse(version="0.3.0")

    app.include_router(repositories_router)
    app.include_router(architecture_router)
    app.include_router(generation_router)
    app.include_router(audio_router)
    app.include_router(capture_router)
    app.include_router(video_jobs_router)
    app.include_router(repo_videos_router)
    return app


app = create_app()
