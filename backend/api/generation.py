"""FastAPI endpoints for evidence-grounded storyboard generation."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, status

from backend.intelligence.generation_service import GenerationService
from backend.intelligence.provider import (
    LLMNotConfiguredError,
    LLMOutputValidationError,
    LLMProviderError,
)
from backend.models.generation import (
    GenerationRecord,
    GenerationRequest,
    GenerationStatus,
    GenerationSummary,
)

router = APIRouter(tags=["storyboards"])


def _get_service(request: Request) -> GenerationService:
    return request.app.state.generation_service


@router.post(
    "/api/repositories/{owner}/{repo}/storyboards",
    response_model=GenerationRecord,
    summary="Generate an OVERVIEW or COMPONENT_DEEP_DIVE storyboard synchronously",
)
async def generate_storyboard(
    owner: str,
    repo: str,
    payload: GenerationRequest,
    request: Request,
) -> GenerationRecord:
    service = _get_service(request)
    try:
        record = await service.generate(owner, repo, payload)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except LLMNotConfiguredError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except LLMOutputValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc
    except LLMProviderError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    if record.status == GenerationStatus.VALIDATION_FAILED:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "message": "Generated storyboard failed validation.",
                "storyboard_id": record.storyboard_id,
                "validation_report": record.validation_report.model_dump()
                if record.validation_report
                else None,
            },
        )
    return record


@router.get(
    "/api/repositories/{owner}/{repo}/storyboards",
    response_model=list[GenerationSummary],
    summary="List persisted storyboard generation summaries for a repository",
)
async def list_storyboards(owner: str, repo: str, request: Request) -> list[GenerationSummary]:
    service = _get_service(request)
    return service.list_storyboards(owner, repo)


@router.get(
    "/api/storyboards/{storyboard_id}",
    response_model=GenerationRecord,
    summary="Retrieve a persisted storyboard generation record by ID",
)
async def get_storyboard(storyboard_id: str, request: Request) -> GenerationRecord:
    service = _get_service(request)
    record = service.get_storyboard(storyboard_id)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Storyboard '{storyboard_id}' not found.",
        )
    return record


@router.post(
    "/api/storyboards/{storyboard_id}/resume",
    response_model=GenerationRecord,
    summary="Resume an interrupted or partial storyboard generation from checkpoints",
)
async def resume_storyboard(storyboard_id: str, request: Request) -> GenerationRecord:
    service = _get_service(request)
    try:
        return await service.resume(storyboard_id)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except LLMNotConfiguredError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except LLMProviderError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc
