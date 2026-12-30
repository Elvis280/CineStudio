"""Persistent validated LLM response caching (Milestone 1: Free-Tier AI Infrastructure).

Cache keys bind strictly to:
- repository identity
- commit SHA
- provider and model
- task type
- prompt version
- relevant generation parameters
- input payload content hash
- response schema version / hash

Only successfully Pydantic-validated responses are ever stored.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, TypeVar

from pydantic import BaseModel

from backend.storage.database import RepositoryDatabase

T = TypeVar("T", bound=BaseModel)


def _canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)


def compute_schema_version(response_model: type[BaseModel]) -> str:
    schema_str = _canonical_json(response_model.model_json_schema())
    return hashlib.sha256(schema_str.encode("utf-8")).hexdigest()[:16]


def build_cache_key(
    *,
    repository_id: str,
    commit_sha: str,
    provider: str,
    model: str,
    task_type: str,
    prompt_version: str,
    system_prompt: str,
    user_payload: dict[str, Any],
    response_model: type[BaseModel],
    generation_params: dict[str, Any] | None = None,
) -> tuple[str, str, str]:
    """Return (cache_key, input_hash, schema_version)."""
    input_hash = hashlib.sha256(
        (_canonical_json(user_payload) + "|" + system_prompt).encode("utf-8")
    ).hexdigest()[:24]
    schema_version = compute_schema_version(response_model)
    params_hash = hashlib.sha256(_canonical_json(generation_params or {}).encode("utf-8")).hexdigest()[:12]

    raw_key = "|".join([
        repository_id.lower().strip(),
        commit_sha.strip(),
        provider.lower().strip(),
        model.strip(),
        task_type.strip(),
        prompt_version.strip(),
        params_hash,
        input_hash,
        schema_version,
    ])
    cache_key = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()
    return cache_key, input_hash, schema_version


class LLMResponseCache:
    """SQLite-backed cache for validated structured LLM outputs."""

    def __init__(self, database: RepositoryDatabase) -> None:
        self._db = database

    def get(
        self,
        *,
        cache_key: str,
        response_model: type[T],
    ) -> T | None:
        raw_json = self._db.get_cached_llm_response(cache_key)
        if raw_json is None:
            return None
        try:
            return response_model.model_validate_json(raw_json)
        except Exception:
            # Schema drift or corrupted entry — treat as cache miss so fresh call refreshes it
            return None

    def put(
        self,
        *,
        cache_key: str,
        repository_id: str,
        commit_sha: str,
        provider: str,
        model: str,
        task_type: str,
        prompt_version: str,
        input_hash: str,
        schema_version: str,
        validated_data: BaseModel,
    ) -> None:
        self._db.save_cached_llm_response(
            cache_key=cache_key,
            repository_id=repository_id,
            commit_sha=commit_sha,
            provider=provider,
            model=model,
            task_type=task_type,
            prompt_version=prompt_version,
            input_hash=input_hash,
            schema_version=schema_version,
            response_json=validated_data.model_dump_json(),
        )

    def prune(
        self,
        *,
        max_entries: int = 500,
        max_age_days: int = 30,
        preserve_keys: set[str] | None = None,
    ) -> int:
        return self._db.prune_llm_response_cache(
            max_entries=max_entries,
            max_age_days=max_age_days,
            preserve_keys=preserve_keys,
        )
