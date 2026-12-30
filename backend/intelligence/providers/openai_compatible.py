"""Reusable OpenAI-compatible HTTP transport for structured JSON generation.

Supports Groq, Gemini OpenAI-compatible endpoint, Ollama, vLLM, LM Studio, and any
OpenAI-compatible `/chat/completions` server. Never sends GITHUB_TOKEN.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from backend.config import Settings
from backend.intelligence.capabilities import ModelCapabilities
from backend.intelligence.provider import (
    LLMGenerationResult,
    LLMNotConfiguredError,
    LLMOutputValidationError,
    LLMProvider,
    LLMProviderError,
)
from backend.intelligence.retry_policy import (
    RETRYABLE_CATEGORIES,
    ErrorCategory,
    classify_http_error,
    compute_backoff_seconds,
    parse_retry_after_seconds,
)

T = TypeVar("T", bound=BaseModel)

_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*\n(.*?)```", re.DOTALL | re.IGNORECASE)


class OpenAICompatibleProvider(LLMProvider):
    """Async HTTPX adapter for OpenAI-compatible `/chat/completions` endpoints."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        name: str = "openai_compatible",
        base_url: str | None = None,
        model: str | None = None,
        api_key: str | None = None,
        timeout_seconds: float | None = None,
        max_retries: int | None = None,
        capabilities: ModelCapabilities | None = None,
        reasoning_effort: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        resolved_base = (base_url or (settings.llm_base_url if settings else None) or "").strip().rstrip("/")
        resolved_model = (model or (settings.llm_model if settings else None) or "").strip()
        if not resolved_base or not resolved_model:
            raise LLMNotConfiguredError(
                f"Provider '{name}' requires base_url and model to be configured."
            )

        self._name = name
        self._base_url = resolved_base
        self._model = resolved_model
        self._api_key = api_key if api_key is not None else (settings.llm_api_key if settings else None)
        timeout = timeout_seconds if timeout_seconds is not None else (settings.llm_timeout_seconds if settings else 60.0)
        self._timeout = httpx.Timeout(timeout)
        self._max_retries = max_retries if max_retries is not None else (settings.llm_max_retries if settings else 2)
        self._capabilities = capabilities or ModelCapabilities()
        self._reasoning_effort = reasoning_effort
        self._transport = transport

    @property
    def provider_name(self) -> str:
        return self._name

    @property
    def model_name(self) -> str:
        return self._model

    @property
    def is_mock(self) -> bool:
        return False

    @property
    def capabilities(self) -> ModelCapabilities:
        return self._capabilities

    def _build_response_format(self, response_model: type[BaseModel]) -> dict[str, Any]:
        """Select JSON Schema or JSON Object mode based on declared model capabilities."""
        raw_schema = response_model.model_json_schema()
        if self._capabilities.json_schema_mode and self._capabilities.strict_schema_support:
            if not _has_freeform_object(raw_schema):
                schema = _prepare_strict_json_schema(raw_schema)
                return {
                    "type": "json_schema",
                    "json_schema": {
                        "name": response_model.__name__,
                        "strict": True,
                        "schema": schema,
                    },
                }
            # Models with free-form dict fields cannot satisfy strict additionalProperties: false;
            # downgrade to json_object mode while keeping full Pydantic validation.
            if self._capabilities.json_object_mode:
                return {"type": "json_object"}
        if self._capabilities.json_schema_mode:
            return {
                "type": "json_schema",
                "json_schema": {
                    "name": response_model.__name__,
                    "strict": False,
                    "schema": raw_schema,
                },
            }
        return {"type": "json_object"}

    def _build_request_body(
        self,
        messages: list[dict[str, str]],
        response_model: type[BaseModel],
        *,
        force_json_object: bool = False,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self._model,
            "messages": messages,
            "temperature": 0.2,
            "response_format": (
                {"type": "json_object"}
                if force_json_object
                else self._build_response_format(response_model)
            ),
        }
        if self._capabilities.supports_reasoning_effort and self._reasoning_effort:
            body["reasoning_effort"] = self._reasoning_effort
        return body

    async def generate_structured(
        self,
        *,
        task_name: str,
        system_prompt: str,
        user_payload: dict,
        response_model: type[T],
        max_retries: int | None = None,
    ) -> T:
        result = await self.generate_structured_with_meta(
            task_name=task_name,
            system_prompt=system_prompt,
            user_payload=user_payload,
            response_model=response_model,
            max_retries=max_retries,
        )
        return result.data

    async def generate_structured_with_meta(
        self,
        *,
        task_name: str,
        system_prompt: str,
        user_payload: dict,
        response_model: type[T],
        max_retries: int | None = None,
        before_retry=None,
        max_output_tokens: int | None = None,
    ) -> LLMGenerationResult[T]:
        retries = self._max_retries if max_retries is None else max_retries
        endpoint = f"{self._base_url}/chat/completions"

        # Strictly isolate outbound headers — never attach GITHUB_TOKEN.
        headers: dict[str, str] = {
            "Content-Type": "application/json",
            "User-Agent": "RepoSketch-Storytelling/0.3.1",
        }
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"

        schema_json = json.dumps(response_model.model_json_schema(),separators=(",",":"))
        system_text = (
            f"{system_prompt}\n\n"
            "Respond ONLY with a single valid JSON object matching the requested schema. "
            "Do not output executable HTML, JavaScript, CSS, or shell commands."
        )
        user_text=json.dumps(user_payload,ensure_ascii=False,separators=(",",":"))

        start = time.monotonic()
        last_error: str | None = None
        last_usage: dict[str, Any] | None = None
        force_json_object = False

        async with httpx.AsyncClient(
            headers=headers,
            timeout=self._timeout,
            transport=self._transport,
        ) as client:
            for attempt in range(retries + 1):
                if attempt and before_retry is not None:
                    await before_retry()
                # JSON Schema-capable providers receive the schema in response_format;
                # send it in the text only when the provider uses JSON-object mode.
                response_format={"type":"json_object"} if force_json_object else self._build_response_format(response_model)
                message_system=system_text if response_format.get("type")=="json_schema" else system_text+"\nJSON Schema:"+schema_json
                messages=[{"role":"system","content":message_system},{"role":"user","content":user_text}]
                req_body = self._build_request_body(
                    messages,
                    response_model,
                    force_json_object=force_json_object,
                )
                if max_output_tokens is not None:
                    req_body["max_tokens"]=max_output_tokens
                try:
                    response = await client.post(endpoint, json=req_body)
                except httpx.TimeoutException as exc:
                    err = LLMProviderError(
                        f"Provider '{self._name}' timed out during '{task_name}': {exc}",
                        category=ErrorCategory.TIMEOUT,
                    )
                    if attempt < retries:
                        await asyncio.sleep(compute_backoff_seconds(attempt))
                        continue
                    raise err from exc
                except httpx.TransportError as exc:
                    err = LLMProviderError(
                        f"Provider '{self._name}' transport error during '{task_name}': {exc}",
                        category=ErrorCategory.TRANSIENT,
                    )
                    if attempt < retries:
                        await asyncio.sleep(compute_backoff_seconds(attempt))
                        continue
                    raise err from exc

                if response.status_code >= 400:
                    body_text = response.text
                    if self._api_key:
                        body_text = body_text.replace(self._api_key, '[REDACTED]')
                    body_text = body_text[:400]
                    category = classify_http_error(response.status_code, body_text)
                    retry_after = parse_retry_after_seconds(response.headers.get("Retry-After"))

                    # Try JSON-object mode once if schema mode was rejected or
                    # failed to generate valid JSON. Pydantic still validates it.
                    if (
                        category in {ErrorCategory.UNSUPPORTED_PARAMETER, ErrorCategory.VALIDATION}
                        and response_format.get("type") == "json_schema"
                        and self._capabilities.json_object_mode
                        and attempt < retries
                    ):
                        force_json_object = True
                        continue

                    err = LLMProviderError(
                        f"Provider '{self._name}' returned HTTP {response.status_code} "
                        f"during '{task_name}': {body_text}",
                        category=category,
                        status_code=response.status_code,
                        retry_after_seconds=retry_after,
                        response_headers=dict(response.headers),
                    )
                    if response.status_code != 413 and category in RETRYABLE_CATEGORIES and attempt < retries:
                        # Avoid sleeping very long Retry-After in-loop; let router fall back instead.
                        if retry_after is not None and retry_after > 5.0:
                            raise err
                        await asyncio.sleep(
                            compute_backoff_seconds(attempt, base_seconds=3.0 if category == ErrorCategory.TRANSIENT else 0.5, retry_after_seconds=retry_after)
                        )
                        continue
                    raise err

                try:
                    data = response.json()
                    if isinstance(data.get("usage"), dict):
                        last_usage = data["usage"]
                    content = data["choices"][0]["message"]["content"]
                except (ValueError, KeyError, IndexError, TypeError) as exc:
                    raise LLMOutputValidationError(
                        f"Malformed chat completion response from '{self._name}' during '{task_name}': {exc}"
                    ) from exc

                raw_json = _extract_json_text(str(content))
                try:
                    parsed = response_model.model_validate_json(raw_json)
                    elapsed_ms = (time.monotonic() - start) * 1000.0
                    return LLMGenerationResult(
                        data=parsed,
                        provider_name=self._name,
                        model_name=self._model,
                        raw_usage=last_usage,
                        latency_ms=elapsed_ms,
                        retry_count=attempt,
                        is_mock=False,
                        reasoning_included_in_total=self._capabilities.reasoning_included_in_total,
                        response_headers=dict(response.headers),
                    )
                except ValidationError as exc:
                    last_error = str(exc)
                    if self._api_key:
                        last_error = last_error.replace(self._api_key, '[REDACTED]')
                    if attempt < retries:
                        messages.append({"role": "assistant", "content": str(content)})
                        messages.append(
                            {
                                "role": "user",
                                "content": (
                                    "Your previous JSON failed schema validation:\n"
                                    f"{last_error[:800]}\n"
                                    "Fix all errors and return ONLY the valid JSON object."
                                ),
                            }
                        )
                        continue

        raise LLMOutputValidationError(
            f"Provider '{self._name}' failed to produce valid {response_model.__name__} "
            f"for '{task_name}' after {retries + 1} attempt(s): {last_error}"
        )


def _extract_json_text(content: str) -> str:
    stripped = content.strip()
    match = _JSON_FENCE_RE.search(stripped)
    if match:
        return match.group(1).strip()
    return stripped


def _has_freeform_object(schema: dict[str, Any]) -> bool:
    """Return True if a JSON Schema contains an open object (e.g. dict[str, Any])."""
    if schema.get("type") == "object" and "properties" not in schema:
        return True
    if schema.get("additionalProperties") is True:
        return True
    for key in ("properties", "$defs"):
        container = schema.get(key)
        if isinstance(container, dict):
            for val in container.values():
                if isinstance(val, dict) and _has_freeform_object(val):
                    return True
    items = schema.get("items")
    if isinstance(items, dict) and _has_freeform_object(items):
        return True
    for opt in schema.get("anyOf") or []:
        if isinstance(opt, dict) and _has_freeform_object(opt):
            return True
    return False


def _prepare_strict_json_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Recursively prepare a JSON Schema for strict-mode providers (e.g. Groq).

    Strict JSON Schema requires `additionalProperties: false` and `required` to
    list every key present in `properties` on every object schema.
    """
    node = dict(schema)
    if node.get("type") == "object" and "properties" in node:
        node.setdefault("additionalProperties", False)
        node["properties"] = {
            k: _prepare_strict_json_schema(v) if isinstance(v, dict) else v
            for k, v in node["properties"].items()
        }
        node["required"] = list(node["properties"].keys())
    if "$defs" in node and isinstance(node["$defs"], dict):
        node["$defs"] = {
            k: _prepare_strict_json_schema(v) if isinstance(v, dict) else v
            for k, v in node["$defs"].items()
        }
    if "items" in node and isinstance(node["items"], dict):
        node["items"] = _prepare_strict_json_schema(node["items"])
    if "anyOf" in node and isinstance(node["anyOf"], list):
        node["anyOf"] = [
            _prepare_strict_json_schema(item) if isinstance(item, dict) else item
            for item in node["anyOf"]
        ]
    return node
