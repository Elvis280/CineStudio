"""FastAPI endpoints for audio synthesis, status, scene timings, and compiled timelines."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, status

from backend.audio.audio_service import AudioService
from backend.models.audio import NarrationAudio, VoiceConfig
from backend.models.timeline import AudioSynthesisRequest, SceneTimeline, VideoTimeline
from backend.storage.database import RepositoryDatabase

router = APIRouter(prefix="/api/storyboards", tags=["audio"])


def _get_audio_service(request: Request) -> AudioService:
    return request.app.state.audio_service


def _get_db(request: Request) -> RepositoryDatabase:
    return request.app.state.database


def _load_validated_storyboard(db: RepositoryDatabase, storyboard_id: str):
    record = db.get_generation_record(storyboard_id)
    if record is None or record.storyboard is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Validated storyboard '{storyboard_id}' not found.",
        )
    return record.storyboard


@router.post("/{storyboard_id}/audio", response_model=dict)
async def synthesize_storyboard_audio(
    storyboard_id: str,
    payload: AudioSynthesisRequest | None = None,
    request: Request = None,  # type: ignore[assignment]
) -> dict:
    db = _get_db(request)
    service = _get_audio_service(request)
    storyboard = _load_validated_storyboard(db, storyboard_id)

    req = payload or AudioSynthesisRequest()
    base_cfg = service.default_voice_config()
    cfg = VoiceConfig(
        provider=base_cfg.provider,
        voice=req.voice or base_cfg.voice,
        rate=req.rate or base_cfg.rate,
        pitch=req.pitch or base_cfg.pitch,
        volume=req.volume or base_cfg.volume,
    )

    narration_audio, timeline = await service.synthesize_storyboard(
        storyboard,
        voice_config=cfg,
        intro_padding_seconds=req.intro_padding_seconds,
        outro_padding_seconds=req.outro_padding_seconds,
        retry_failed_only=req.retry_failed_only,
        force_refresh=req.force_refresh,
    )
    return {
        "narration_audio": narration_audio.model_dump(mode="json"),
        "timeline": timeline.model_dump(mode="json"),
    }


@router.get("/{storyboard_id}/audio", response_model=dict)
async def get_storyboard_audio_status(storyboard_id: str, request: Request) -> dict:
    db = _get_db(request)
    artifacts = db.get_audio_artifacts_for_storyboard(storyboard_id)
    if not artifacts:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No audio artifacts found for storyboard '{storyboard_id}'.",
        )
    failed = [a.scene_id for a in artifacts if a.status.value != "complete"]
    total_dur = sum(a.measured_duration_seconds or 0.0 for a in artifacts)
    overall = "complete" if not failed else ("partial" if len(failed) < len(artifacts) else "failed")
    return {
        "storyboard_id": storyboard_id,
        "status": overall,
        "scene_count": len(artifacts),
        "failed_scene_ids": failed,
        "total_audio_duration_seconds": round(total_dur, 4),
        "artifacts": [a.model_dump(mode="json") for a in artifacts],
    }


@router.get("/{storyboard_id}/timeline", response_model=VideoTimeline)
async def get_video_timeline(storyboard_id: str, request: Request) -> VideoTimeline:
    db = _get_db(request)
    timeline = db.get_video_timeline(storyboard_id)
    if timeline is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No compiled timeline found for storyboard '{storyboard_id}'.",
        )
    return timeline


@router.get("/{storyboard_id}/scenes/{scene_id}/timing", response_model=SceneTimeline)
async def get_scene_timing(storyboard_id: str, scene_id: str, request: Request) -> SceneTimeline:
    db = _get_db(request)
    timeline = db.get_video_timeline(storyboard_id)
    if timeline is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No compiled timeline found for storyboard '{storyboard_id}'.",
        )
    for st in timeline.scenes:
        if st.scene_id == scene_id:
            return st
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=f"Scene '{scene_id}' not found in timeline '{storyboard_id}'.",
    )
