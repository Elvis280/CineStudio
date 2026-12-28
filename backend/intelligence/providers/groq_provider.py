"""Groq provider adapter reusing the shared OpenAI-compatible HTTP transport."""

from __future__ import annotations

import httpx

from backend.intelligence.capabilities import ModelCapabilities
from backend.intelligence.providers.openai_compatible import OpenAICompatibleProvider

GROQ_DEFAULT_BASE_URL = "https://api.groq.com/openai/v1"
GROQ_DEFAULT_MODEL = "openai/gpt-oss-20b"


class GroqProvider(OpenAICompatibleProvider):
    """Groq OpenAI-compatible adapter supporting strict JSON Schema and reasoning_effort."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str = GROQ_DEFAULT_MODEL,
        base_url: str = GROQ_DEFAULT_BASE_URL,
        timeout_seconds: float = 60.0,
        max_retries: int = 2,
        capabilities: ModelCapabilities | None = None,
        reasoning_effort: str | None = "low",
        transport: httpx.AsyncBaseTransport | None = None,
        name: str = "groq",
    ) -> None:
        caps = capabilities or ModelCapabilities(
            json_object_mode=True,
            json_schema_mode=True,
            strict_schema_support=True,
            max_context_tokens=131_072,
            max_completion_tokens=8_192,
            supports_reasoning_effort=True,
            reports_token_usage=True,
            reasoning_included_in_total=True,
        )
        super().__init__(
            name=name,
            base_url=base_url,
            model=model,
            api_key=api_key,
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
            capabilities=caps,
            reasoning_effort=reasoning_effort,
            transport=transport,
        )
