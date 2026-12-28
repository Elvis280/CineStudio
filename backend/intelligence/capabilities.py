"""Provider capability metadata, task identifiers, and YAML routing config models."""

from __future__ import annotations

from enum import Enum
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field


class TaskType(str, Enum):
    """Supported storytelling tasks that can be routed independently."""

    CHAPTER_PLANNING = "chapter_planning"
    SCRIPTWRITING = "scriptwriting"
    VISUAL_DIRECTION = "visual_direction"


class ModelCapabilities(BaseModel):
    """Explicit capability flags for a configured model."""

    json_object_mode: bool = True
    json_schema_mode: bool = False
    strict_schema_support: bool = False
    max_context_tokens: int = Field(default=16_384, ge=256)
    max_completion_tokens: int = Field(default=4_096, ge=128)
    supports_reasoning_effort: bool = False
    reports_token_usage: bool = True
    reasoning_included_in_total: bool = True


class ProviderConfig(BaseModel):
    """Configuration for one named LLM provider entry in llm_providers.yaml."""

    name: str
    enabled: bool = True
    adapter: str = "openai_compatible"  # groq | gemini | openai_compatible | mock
    base_url: str
    api_key_env: str | None = None
    model_env: str | None = None
    model: str = ""
    timeout_seconds: float = Field(default=60.0, ge=1.0)
    max_retries: int = Field(default=2, ge=0)
    max_requests_per_minute: int = Field(default=30, ge=1)
    max_tokens_per_minute: int = Field(default=30_000, ge=100)
    max_tokens_per_generation: int = Field(default=40_000, ge=500)
    capabilities: ModelCapabilities = Field(default_factory=ModelCapabilities)


class RoutingRule(BaseModel):
    """Primary and fallback provider chain for a specific task type."""

    primary: str
    fallbacks: list[str] = Field(default_factory=list)

    def candidate_chain(self) -> list[str]:
        seen: set[str] = set()
        chain: list[str] = []
        for name in [self.primary, *self.fallbacks]:
            if name and name not in seen:
                seen.add(name)
                chain.append(name)
        return chain


class BudgetConfig(BaseModel):
    """Global per-generation budgets across all providers and retries."""

    max_total_tokens_per_generation: int = Field(default=60_000, ge=500)
    max_llm_calls_per_generation: int = Field(default=25, ge=1)
    max_generation_seconds: float = Field(default=180.0, ge=5.0)


class RouterConfig(BaseModel):
    """Full parsed YAML configuration for multi-provider LLM routing."""

    providers: dict[str, ProviderConfig] = Field(default_factory=dict)
    routing: dict[str, RoutingRule] = Field(default_factory=dict)
    budgets: BudgetConfig = Field(default_factory=BudgetConfig)


def load_router_config(path: Path | str) -> RouterConfig:
    """Load and validate a YAML LLM router configuration file."""
    cfg_path = Path(path)
    if not cfg_path.exists():
        raise FileNotFoundError(f"LLM router config file not found: {cfg_path}")

    raw: Any = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"LLM router config at {cfg_path} must be a YAML mapping.")

    providers: dict[str, ProviderConfig] = {}
    for name, body in (raw.get("providers") or {}).items():
        if not isinstance(body, dict):
            continue
        providers[str(name)] = ProviderConfig(name=str(name), **body)

    routing: dict[str, RoutingRule] = {}
    for task_name, body in (raw.get("routing") or {}).items():
        if isinstance(body, dict):
            routing[str(task_name)] = RoutingRule(**body)

    budgets = BudgetConfig(**(raw.get("budgets") or {}))
    return RouterConfig(providers=providers, routing=routing, budgets=budgets)
