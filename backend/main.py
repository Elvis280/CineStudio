"""FastAPI application entrypoint for RepoSketch."""

from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import replace
from typing import AsyncIterator
from pathlib import Path

import httpx
import logging
import sqlite3
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware

from backend.api.architecture import router as architecture_router
from backend.api.access import install_access_gate
from backend.api.repositories import router as repositories_router
from backend.api.system import router as system_router
from backend.api.video_jobs import router as video_jobs_router
from backend.architecture.architecture_service import ArchitectureService
from backend.audio.provider import AudioProvider
from backend.orchestration.pipeline import VideoOrchestrationService
from backend.orchestration.remote_worker import RemoteVideoJobWorker
from backend.orchestration.worker import VideoJobWorker
from backend.config import Settings, get_settings
from backend.graph.builder import KnowledgeGraphBuilder
from backend.models.repository import HealthResponse
from backend.intelligence.provider import LLMNotConfiguredError
from backend.services.repository_service import RepositoryService
from backend.storage.database import RepositoryDatabase


def create_app(
    *,
    settings: Settings | None = None,
    github_transport: httpx.AsyncBaseTransport | None = None,
    gitdiagram_transport: httpx.AsyncBaseTransport | None = None,
    audio_provider: AudioProvider | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application."""
    app_settings = settings or get_settings()
    if app_settings.public_deployment:
        if not app_settings.access_token or len(app_settings.access_token) < 24 or not app_settings.secure_session_cookie:
            raise ValueError("Public deployment requires a strong access token and secure session cookies behind HTTPS.")
        if app_settings.llm_provider not in {"router", "disabled"}:
            raise ValueError("Public deployment requires the free-only LLM router.")
        if app_settings.llm_provider == "router":
            from backend.intelligence.capabilities import load_router_config
            if not load_router_config(app_settings.llm_router_config).free_only_mode:
                raise ValueError("Public deployment must keep free_only_mode enabled.")
        if (app_settings.groq_api_key or app_settings.gemini_api_key) and not app_settings.free_tier_confirmed:
            raise ValueError("Confirm all provider accounts are on the free tier before public deployment.")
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
    video_orchestration = VideoOrchestrationService(
        app_settings,
        database,
        audio_provider=audio_provider,
        architecture_service=arch_service,
    )
    if app_settings.worker_url:
        video_worker = RemoteVideoJobWorker(
            video_orchestration,
            worker_url=app_settings.worker_url,
            internal_token=app_settings.internal_token,
        )
    else:
        video_worker = VideoJobWorker(video_orchestration, max_concurrency=1)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        database.initialize()
        video_worker.recover_interrupted()
        video_worker.recover_queued()
        try:
            yield
        finally:
            await video_worker.shutdown()

    app = FastAPI(
        title="RepoSketch Backend API",
        description=(
            "Repository ingestion, deterministic technology detection, GitDiagram "
            "integration, persistent knowledge graph, and evidence-grounded storyboard generation."
        ),
        version="0.3.0",
        lifespan=lifespan,
        docs_url=None if app_settings.public_deployment else "/docs",
        redoc_url=None if app_settings.public_deployment else "/redoc",
        openapi_url=None if app_settings.public_deployment else "/openapi.json",
    )
    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, exc: RequestValidationError):
        # Do not return the rejected input: it may contain secrets.
        issues = [{"loc": item["loc"], "msg": "Invalid value." if item["type"] == "value_error" else item["msg"], "type": item["type"]}
                  for item in exc.errors()]
        return JSONResponse(status_code=422, content={"detail": issues})

    @app.exception_handler(LLMNotConfiguredError)
    async def provider_config_error(request: Request, exc: LLMNotConfiguredError):
        return JSONResponse(status_code=503, content={"detail": "The AI provider configuration is missing or invalid. Check config/llm_providers.yaml and API settings, then retry."})

    @app.exception_handler(sqlite3.Error)
    async def database_error(request: Request, exc: sqlite3.Error):
        logging.getLogger(__name__).error("Database operation failed: %s", type(exc).__name__)
        return JSONResponse(status_code=503, content={"detail": "The local database is unavailable. Check storage permissions and retry."})

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception):
        # Log method + path (never query string, headers, or body) so 500s are diagnosable without leaking secrets.
        logging.getLogger(__name__).error("API %s %s failed: %s", request.method, request.url.path, type(exc).__name__)
        return JSONResponse(status_code=500, content={"detail": "RepoSketch could not complete the request. Check the local backend and try again."})

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    install_access_gate(app,token=app_settings.access_token,secure=app_settings.secure_session_cookie)
    app.state.settings = app_settings
    app.state.database = database
    app.state.repository_service = service
    app.state.architecture_service = arch_service
    app.state.graph_builder = graph_builder
    app.state.video_orchestration = video_orchestration
    app.state.video_worker = video_worker

    # One private workspace. User credentials remain in process memory.
    def set_runtime_credentials(
        groq_key: str | None,
        gemini_key: str | None,
        *,
        github_token: str | None = None,
        enabled: bool,
    ) -> None:
        if video_worker.busy or any(job.status.value in {"running", "queued"} for job in database.list_video_jobs(limit=500)):
            raise RuntimeError("Finish or cancel active video jobs before changing API keys.")
        if not enabled:
            updated = app_settings
        else:
            current = app.state.settings
            effective_github = github_token if github_token is not None else current.github_token
            if groq_key is None and gemini_key is None:
                # GitHub-token-only update: keep existing LLM credentials & mode untouched.
                updated = replace(current, github_token=effective_github)
            else:
                updated = replace(
                    app_settings,
                    byok_active=True,
                    groq_api_key=groq_key,
                    gemini_api_key=gemini_key,
                    github_token=effective_github,
                    llm_provider="router",
                    llm_api_key=None,
                    llm_model=None,
                    llm_base_url=None,
                    gemini_tts_free_tier=bool(gemini_key),
                    free_tier_confirmed=True,
                )
        new_repo_service = RepositoryService(updated, database, github_transport=github_transport)
        new_video = VideoOrchestrationService(updated, database, audio_provider=audio_provider, architecture_service=arch_service)
        app.state.repository_service = new_repo_service
        app.state.video_orchestration = new_video
        video_worker.service = new_video
        app.state.settings = updated

    app.state.set_runtime_credentials = set_runtime_credentials

    @app.get("/health", response_model=HealthResponse, tags=["health"])
    async def health() -> HealthResponse:
        return HealthResponse(version="0.3.0")

    app.include_router(repositories_router)
    app.include_router(architecture_router)
    app.include_router(video_jobs_router)
    app.include_router(system_router)
    if app_settings.serve_frontend:
        dist=Path("frontend/dist").resolve()
        if not (dist/"index.html").is_file():
            raise RuntimeError("Build the frontend before enabling REPOSKETCH_SERVE_FRONTEND.")
        @app.get("/{asset_path:path}",include_in_schema=False)
        async def frontend_app(asset_path:str):
            if asset_path in {"api","health"} or asset_path.startswith(("api/","health/")):
                raise HTTPException(status_code=404)
            target=(dist/asset_path).resolve()
            if dist not in target.parents and target!=dist:
                raise HTTPException(status_code=404)
            if target.is_file():
                return FileResponse(target)
            if Path(asset_path).suffix:
                raise HTTPException(status_code=404)
            return FileResponse(dist/"index.html")
    return app


app = create_app()
