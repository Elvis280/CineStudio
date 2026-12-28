"""FastAPI application entrypoint for RepoSketch."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator

import httpx
from fastapi import FastAPI

from backend.api.architecture import router as architecture_router
from backend.api.generation import router as generation_router
from backend.api.repositories import router as repositories_router
from backend.architecture.architecture_service import ArchitectureService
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

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        database.initialize()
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
    app.state.settings = app_settings
    app.state.database = database
    app.state.repository_service = service
    app.state.architecture_service = arch_service
    app.state.graph_builder = graph_builder
    app.state.generation_service = generation_service

    @app.get("/health", response_model=HealthResponse, tags=["health"])
    async def health() -> HealthResponse:
        return HealthResponse(version="0.3.0")

    app.include_router(repositories_router)
    app.include_router(architecture_router)
    app.include_router(generation_router)
    return app


app = create_app()
