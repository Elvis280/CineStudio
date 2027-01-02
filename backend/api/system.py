"""Lightweight system quota & provider availability endpoint (zero secret leakage)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
import re
import os
import shutil
from pathlib import Path
from fastapi.responses import JSONResponse

from backend.models.narration import narration_options
from backend.intelligence.provider_registry import ProviderRegistry
from backend.intelligence.capabilities import load_router_config
from backend.intelligence.router import LLMRouter

router = APIRouter(prefix="/api/system", tags=["system"])


@router.get("/readiness")
def readiness(request: Request):
    try:
        request.app.state.database.list_video_jobs(limit=1)
        database=True
    except Exception:
        database=False
    settings=request.app.state.settings
    if settings.worker_url:
        import urllib.request, json as _json
        worker_ok = False
        worker_busy = False
        try:
            with urllib.request.urlopen(f"{settings.worker_url}/health", timeout=3) as resp:
                if resp.status == 200:
                    wdata = _json.loads(resp.read().decode("utf-8"))
                    worker_ok = wdata.get("status") == "ok"
                    worker_busy = bool(wdata.get("busy"))
        except Exception:
            worker_ok = False
        data = {
            "database": database,
            "mode": "hybrid",
            "worker": {"configured": True, "reachable": worker_ok, "busy": worker_busy},
            "ready": database and worker_ok,
        }
        return JSONResponse(data, status_code=200 if data["ready"] else 503)

    binaries={name:bool(shutil.which(name)) for name in ("node","ffmpeg","ffprobe","npx")}
    configured_renderer=os.getenv("REPOSKETCH_HYPERFRAMES_BIN")
    binaries["hyperframes"]=Path(configured_renderer).is_file() if configured_renderer else binaries["npx"]
    model=Path(settings.gemini_tts_whisper_model) if settings.gemini_tts_whisper_model else Path.home()/".cache"/"whisper"/"base.pt"
    whisper_python=settings.gemini_tts_whisper_python
    whisper_ready=model.is_file() and (not whisper_python or bool(shutil.which(whisper_python)) or Path(whisper_python).is_file())
    gemini_ready=not settings.gemini_tts_free_tier or bool(settings.gemini_api_key and whisper_ready)
    data={"database":database,"mode":"embedded","binaries":binaries,"gemini_tts":{"enabled":settings.gemini_tts_free_tier,"alignment_ready":whisper_ready},
          "ready":database and all(binaries.values()) and gemini_ready}
    return JSONResponse(data,status_code=200 if data["ready"] else 503)


@router.get("/quota")
def get_quota_snapshot(request: Request) -> dict:
    """Return provider availability, free-only mode status, budgets, and remaining quotas."""
    settings = request.app.state.settings
    db = request.app.state.database
    registry = ProviderRegistry.from_settings(settings)
    llm_router = LLMRouter(registry, database=db)
    cfg = registry.config
    return {
        "free_only_mode": cfg.free_only_mode,
        "budgets": cfg.budgets.model_dump(),
        "providers": registry.availability_snapshot(),
        "quotas": llm_router.quota_snapshot(),
        "note": (
            "Configured limits are engineering targets; actual free-tier eligibility "
            "depends on each user's provider account and billing configuration."
        ),
    }


@router.get("/narration-options")
def get_narration_options(request: Request) -> dict:
    settings = request.app.state.settings
    return narration_options(gemini_available=bool(settings.gemini_api_key and settings.gemini_tts_free_tier))


def _credential_status(request: Request) -> JSONResponse:
    settings = request.app.state.settings
    return JSONResponse(
        {"mode": "byok" if settings.byok_active else "server",
         "groq_configured": bool(settings.groq_api_key),
         "gemini_configured": bool(settings.gemini_api_key),
         "github_configured": bool(settings.github_token),
         "gemini_tts_enabled": bool(settings.gemini_api_key and settings.gemini_tts_free_tier),
         "storage": "memory" if settings.byok_active else "environment",
         "free_only_mode": load_router_config(settings.llm_router_config).free_only_mode},
        headers={"Cache-Control": "no-store"},
    )


def _require_credential_access(request: Request) -> None:
    settings = request.app.state.settings
    local_client = request.client is not None and request.client.host in {"127.0.0.1", "::1"}
    # A loopback-published Docker Compose port arrives from the Docker bridge.
    # This explicit opt-in is only for the private local Compose configuration;
    # public deployment still requires the authenticated access gate.
    local_workspace = settings.local_docker_workspace and not settings.public_deployment
    if not settings.access_token and not (local_client or local_workspace):
        raise HTTPException(403, "API key settings require an authenticated or local workspace.")
    if not load_router_config(settings.llm_router_config).free_only_mode:
        raise HTTPException(409, "BYOK requires the free-only provider router.")


@router.get("/credentials")
async def credential_status(request: Request):
    _require_credential_access(request)
    return _credential_status(request)


@router.put("/credentials")
async def configure_credentials(request: Request):
    _require_credential_access(request)
    # Manual validation prevents malformed secrets being echoed in a 422 response.
    try:
        body = await request.body()
        if len(body) > 4096:
            raise ValueError()
        import json
        data = json.loads(body)
        if not isinstance(data, dict) or set(data) - {"groq_api_key", "gemini_api_key", "github_token", "free_tier_confirmed"}:
            raise ValueError()
        keys = []
        for name in ("groq_api_key", "gemini_api_key", "github_token"):
            key = data.get(name)
            if key is None or key == "":
                keys.append(None)
            elif isinstance(key, str) and re.fullmatch(
                r"[A-Za-z0-9_.-]{16,512}" if name in {"gemini_api_key", "github_token"} else r"[A-Za-z0-9_-]{16,256}",
                key.strip(),
            ):
                keys.append(key.strip())
            else:
                raise ValueError()
        groq_key, gemini_key, github_token = keys
        has_llm_key = bool(groq_key or gemini_key)
        if has_llm_key and data.get("free_tier_confirmed") is not True:
            raise HTTPException(400, "Confirm both supplied provider accounts are on unbilled free tiers.")
        if not any(keys):
            raise HTTPException(400, "Enter at least one API key or GitHub token.")
    except HTTPException:
        raise
    except (ValueError, TypeError, UnicodeError):
        raise HTTPException(400, "Invalid API credential input.") from None
    try:
        request.app.state.set_runtime_credentials(
            groq_key, gemini_key, github_token=github_token, enabled=True
        )
    except RuntimeError:
        raise HTTPException(409, "Finish or cancel active video jobs before changing API keys.") from None
    return _credential_status(request)


@router.delete("/credentials")
async def clear_credentials(request: Request):
    _require_credential_access(request)
    try:
        request.app.state.set_runtime_credentials(None, None, github_token=None, enabled=False)
    except RuntimeError:
        raise HTTPException(409, "Finish or cancel active video jobs before changing API keys.") from None
    return _credential_status(request)
