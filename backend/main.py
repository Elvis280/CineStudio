"""FastAPI application entrypoint for RepoSketch Milestone 1."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator

import httpx
from fastapi import FastAPI

from backend.api.repositories import router as repositories_router
from backend.config import Settings, get_settings
from backend.models.repository import HealthResponse
from backend.services.repository_service import RepositoryService
from backend.storage.database import RepositoryDatabase


def create_app(
    *,
    settings: Settings | None = None,
    github_transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application."""
    app_settings = settings or get_settings()
    database = RepositoryDatabase(app_settings.database_path)
    service = RepositoryService(
        app_settings,
        database,
        github_transport=github_transport,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        database.initialize()
        yield

    app = FastAPI(
        title="RepoSketch Ingestion API",
        description="Repository ingestion, file indexing, and deterministic technology detection backend.",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.settings = app_settings
    app.state.database = database
    app.state.repository_service = service

    @app.get("/health", response_model=HealthResponse, tags=["health"])
    async def health() -> HealthResponse:
        return HealthResponse()

    app.include_router(repositories_router)
    return app


app = create_app()
