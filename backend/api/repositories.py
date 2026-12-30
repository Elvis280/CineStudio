"""FastAPI endpoints for repository indexing and inspection."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, status

from backend.ingestion.github_client import (
    GitHubNotFoundError,
    GitHubPrivateRepositoryError,
    GitHubRateLimitError,
    GitHubUpstreamError,
)
from backend.ingestion.url_parser import InvalidGitHubURLError
from backend.models.repository import (
    IndexRepositoryRequest,
    RepositoryProfile,
    Technology,
)
from backend.services.repository_service import RepositoryService

router = APIRouter(prefix="/api/repositories", tags=["repositories"])


def _get_service(request: Request) -> RepositoryService:
    return request.app.state.repository_service


@router.post(
    "/index",
    response_model=RepositoryProfile,
    status_code=status.HTTP_200_OK,
    summary="Index a public GitHub repository",
)
async def index_repository(
    payload: IndexRepositoryRequest,
    request: Request,
) -> RepositoryProfile:
    service = _get_service(request)
    try:
        return await service.index_repository(
            payload.url,
            force_refresh=payload.force_refresh,
        )
    except InvalidGitHubURLError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except GitHubNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="GitHub repository or revision not found. Check the URL and make sure it is public.",
        ) from exc
    except GitHubRateLimitError as exc:
        headers = {"Retry-After": "60"} if exc.reset_at else None
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="GitHub API rate limit reached. Wait for quota to reset, then try again.",
            headers=headers,
        ) from exc
    except GitHubPrivateRepositoryError as exc:
        raise HTTPException(403, "RepoSketch accepts public GitHub repositories only.") from exc
    except GitHubUpstreamError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN if exc.status_code in {401,403} else status.HTTP_502_BAD_GATEWAY,
            detail="GitHub refused access. Check that the repository is public and GITHUB_TOKEN is valid." if exc.status_code in {401,403} else "GitHub is temporarily unavailable. Retry shortly.",
        ) from exc


@router.get(
    "/{owner}/{repo}",
    response_model=RepositoryProfile,
    summary="Get the latest indexed profile for a repository",
)
async def get_repository(owner: str, repo: str, request: Request) -> RepositoryProfile:
    service = _get_service(request)
    profile = service.get_repository(owner, repo)
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Repository '{owner}/{repo}' has not been indexed yet.",
        )
    return profile


@router.get(
    "/{owner}/{repo}/technologies",
    response_model=list[Technology],
    summary="Get detected technologies for an indexed repository",
)
async def get_repository_technologies(
    owner: str, repo: str, request: Request
) -> list[Technology]:
    service = _get_service(request)
    technologies = service.get_technologies(owner, repo)
    if technologies is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Repository '{owner}/{repo}' has not been indexed yet.",
        )
    return technologies
