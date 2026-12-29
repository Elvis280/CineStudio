"""FastAPI endpoints for Milestone 7: Application Discovery & Secure Screenshot Capture."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, status

from backend.capture.capture_service import ScreenshotCaptureService
from backend.models.application import (
    ApplicationDiscoveryResult,
    CaptureRequest,
    CaptureResult,
    ScreenshotArtifact,
)
from backend.storage.database import RepositoryDatabase

router = APIRouter(prefix="/api/repositories", tags=["screenshots"])


def _get_db(request: Request) -> RepositoryDatabase:
    return request.app.state.database


def _get_capture_service(request: Request) -> ScreenshotCaptureService:
    return request.app.state.capture_service


def _require_profile(db: RepositoryDatabase, owner: str, repo: str):
    profile = db.get_latest_profile(owner, repo)
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Repository '{owner}/{repo}' must be indexed first.",
        )
    return profile


@router.post("/{owner}/{repo}/applications/discover", response_model=ApplicationDiscoveryResult)
async def discover_applications(
    owner: str,
    repo: str,
    payload: CaptureRequest | None = None,
    request: Request = None,  # type: ignore[assignment]
) -> ApplicationDiscoveryResult:
    db = _get_db(request)
    svc = _get_capture_service(request)
    profile = _require_profile(db, owner, repo)
    return svc.discover(profile, user_urls=payload.urls if payload else None)


@router.post("/{owner}/{repo}/screenshots/capture", response_model=CaptureResult)
async def capture_screenshots(
    owner: str,
    repo: str,
    payload: CaptureRequest | None = None,
    request: Request = None,  # type: ignore[assignment]
) -> CaptureResult:
    db = _get_db(request)
    svc = _get_capture_service(request)
    profile = _require_profile(db, owner, repo)
    req = payload or CaptureRequest()
    return await svc.capture_for_repository(profile, req)


@router.get("/{owner}/{repo}/screenshots", response_model=list[ScreenshotArtifact])
async def list_screenshots(owner: str, repo: str, request: Request) -> list[ScreenshotArtifact]:
    db = _get_db(request)
    _require_profile(db, owner, repo)
    return db.list_screenshot_artifacts(owner, repo)


@router.get("/{owner}/{repo}/screenshots/{artifact_id}", response_model=ScreenshotArtifact)
async def get_screenshot(owner: str, repo: str, artifact_id: str, request: Request) -> ScreenshotArtifact:
    db = _get_db(request)
    art = db.get_screenshot_artifact(artifact_id)
    if art is None or art.identity.owner.lower() != owner.lower() or art.identity.repo.lower() != repo.lower():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Screenshot artifact '{artifact_id}' not found for '{owner}/{repo}'.",
        )
    return art


@router.post("/{owner}/{repo}/screenshots/{artifact_id}/refresh", response_model=CaptureResult)
async def refresh_screenshot(
    owner: str,
    repo: str,
    artifact_id: str,
    request: Request,
) -> CaptureResult:
    db = _get_db(request)
    svc = _get_capture_service(request)
    profile = _require_profile(db, owner, repo)
    existing = db.get_screenshot_artifact(artifact_id)
    if existing is None or existing.identity.owner.lower() != owner.lower() or existing.identity.repo.lower() != repo.lower():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Screenshot artifact '{artifact_id}' not found for '{owner}/{repo}'.",
        )
    req = CaptureRequest(
        urls=[existing.original_url],
        viewport_width=existing.viewport_width,
        viewport_height=existing.viewport_height,
        device_scale_factor=existing.device_scale_factor,
        max_pages=1,
        force_refresh=True,
    )
    return await svc.capture_for_repository(profile, req)
