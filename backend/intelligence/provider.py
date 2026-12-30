"""Asynchronous LLM provider interface for structured Pydantic generation."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Generic, TypeVar

from pydantic import BaseModel

from backend.intelligence.retry_policy import ErrorCategory
from backend.intelligence.usage_tracker import redact_secrets

T = TypeVar("T", bound=BaseModel)

PROMPT_VERSION = "1.1.0"


class LLMProviderError(RuntimeError):
    """Base error for LLM provider failures with structured classification."""

    def __init__(
        self,
        message: str,
        *,
        category: ErrorCategory = ErrorCategory.UNKNOWN,
        status_code: int | None = None,
        retry_after_seconds: float | None = None,
        response_headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(redact_secrets(message) or message)
        self.category = category
        self.status_code = status_code
        self.retry_after_seconds = retry_after_seconds
        self.response_headers = dict(response_headers or {})


class LLMNotConfiguredError(LLMProviderError):
    """Raised when generation is requested without a configured LLM provider."""

    def __init__(self, message: str) -> None:
        super().__init__(message, category=ErrorCategory.CONFIG)


class LLMOutputValidationError(LLMProviderError):
    """Raised when an LLM fails to return valid structured output within retry bounds."""

    def __init__(self, message: str) -> None:
        super().__init__(message, category=ErrorCategory.VALIDATION)


@dataclass
class LLMGenerationResult(Generic[T]):
    """Structured result plus provider usage and timing metadata."""

    data: T
    provider_name: str
    model_name: str
    raw_usage: dict[str, Any] | None = None
    latency_ms: float = 0.0
    retry_count: int = 0
    is_mock: bool = False
    reasoning_included_in_total: bool = True
    response_headers: dict[str, str] | None = None


class LLMProvider(ABC):
    """Abstract async interface for structured JSON generation backed by Pydantic."""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Stable identifier for this provider (e.g., 'groq', 'gemini', 'mock')."""

    @property
    @abstractmethod
    def model_name(self) -> str:
        """Model identifier used for generation metadata."""

    @property
    @abstractmethod
    def is_mock(self) -> bool:
        """True only for deterministic mock/development providers."""

    @abstractmethod
    async def generate_structured(
        self,
        *,
        task_name: str,
        system_prompt: str,
        user_payload: dict,
        response_model: type[T],
        max_retries: int = 2,
    ) -> T:
        """Generate and validate a Pydantic response object for the given task."""

    async def generate_structured_with_meta(
        self,
        *,
        task_name: str,
        system_prompt: str,
        user_payload: dict,
        response_model: type[T],
        max_retries: int = 2,
    ) -> LLMGenerationResult[T]:
        """Default wrapper returning structured output with empty usage metadata."""
        data = await self.generate_structured(
            task_name=task_name,
            system_prompt=system_prompt,
            user_payload=user_payload,
            response_model=response_model,
            max_retries=max_retries,
        )
        return LLMGenerationResult(
            data=data,
            provider_name=self.provider_name,
            model_name=self.model_name,
            raw_usage=None,
            latency_ms=0.0,
            retry_count=0,
            is_mock=self.is_mock,
        )
