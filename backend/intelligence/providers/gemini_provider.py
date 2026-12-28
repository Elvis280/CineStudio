"""Google Gemini provider adapter using the official OpenAI-compatible endpoint."""

from __future__ import annotations

import httpx

from backend.intelligence.capabilities import ModelCapabilities
from backend.intelligence.providers.openai_compatible import OpenAICompatibleProvider

GEMINI_DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai"
GEMINI_DEFAULT_MODEL = "gemini-2.5-flash"


class GeminiProvider(OpenAICompatibleProvider):
    """Gemini OpenAI-compatible adapter (never hardcodes deprecated models)."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str = GEMINI_DEFAULT_MODEL,
        base_url: str = GEMINI_DEFAULT_BASE_URL,
        timeout_seconds: float = 60.0,
        max_retries: int = 2,
        capabilities: ModelCapabilities | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        name: str = "gemini",
    ) -> None:
        caps = capabilities or ModelCapabilities(
            json_object_mode=True,
            json_schema_mode=True,
            strict_schema_support=False,
            max_context_tokens=1_048_576,
            max_completion_tokens=8_192,
            supports_reasoning_effort=False,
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
            reasoning_effort=None,
            transport=transport,
        )
