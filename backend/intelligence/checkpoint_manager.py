"""Resumable checkpoint persistence for chapter plans, scripts, scenes, and validation."""

from __future__ import annotations

import hashlib
import json
from typing import TypeVar

from pydantic import BaseModel

from backend.storage.database import RepositoryDatabase

T = TypeVar("T", bound=BaseModel)


def make_checkpoint_key(
    *,
    generation_id: str,
    stage: str,
    chapter_id: str | None = None,
    scene_id: str | None = None,
    context_fingerprint: str,
    prompt_version: str,
    provider_model_sig: str = "",
) -> str:
    """Compute a deterministic checkpoint key invalidated by input/prompt/model changes."""
    raw = "|".join(
        [
            generation_id,
            stage,
            chapter_id or "",
            scene_id or "",
            context_fingerprint,
            prompt_version,
            provider_model_sig,
        ]
    )
    digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]
    return f"chk:{stage}:{digest}"


class CheckpointManager:
    """Reads and writes validated stage checkpoints in SQLite for resumable generation."""

    def __init__(self, database: RepositoryDatabase) -> None:
        self._db = database

    def load(
        self,
        *,
        generation_id: str,
        stage: str,
        chapter_id: str | None,
        scene_id: str | None,
        context_fingerprint: str,
        prompt_version: str,
        model_cls: type[T],
    ) -> tuple[T, str, str] | None:
        """Return (parsed_model, provider_name, model_name) if a matching checkpoint exists."""
        row = self._db.get_generation_checkpoint(
            generation_id=generation_id,
            stage=stage,
            chapter_id=chapter_id,
            scene_id=scene_id,
            context_fingerprint=context_fingerprint,
            prompt_version=prompt_version,
        )
        if row is None:
            return None
        try:
            parsed = model_cls.model_validate_json(row["payload_json"])
        except Exception:
            return None
        return parsed, str(row["provider_name"]), str(row["model_name"])

    def save(
        self,
        *,
        generation_id: str,
        stage: str,
        chapter_id: str | None,
        scene_id: str | None,
        context_fingerprint: str,
        prompt_version: str,
        provider_name: str,
        model_name: str,
        payload: BaseModel,
    ) -> None:
        key = make_checkpoint_key(
            generation_id=generation_id,
            stage=stage,
            chapter_id=chapter_id,
            scene_id=scene_id,
            context_fingerprint=context_fingerprint,
            prompt_version=prompt_version,
            provider_model_sig=f"{provider_name}:{model_name}",
        )
        self._db.save_generation_checkpoint(
            checkpoint_key=key,
            generation_id=generation_id,
            stage=stage,
            chapter_id=chapter_id,
            scene_id=scene_id,
            context_fingerprint=context_fingerprint,
            prompt_version=prompt_version,
            provider_name=provider_name,
            model_name=model_name,
            payload_json=payload.model_dump_json(),
        )
