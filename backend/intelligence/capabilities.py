"""Provider capability metadata, task identifiers, free-only allowlist, and YAML config models."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field
from backend.intelligence.provider import LLMNotConfiguredError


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
    is_free_tier: bool = False
    adapter: str = "openai_compatible"  # groq | gemini | openai_compatible
    base_url: str
    api_key_env: str | None = None
    model_env: str | None = None
    model: str = ""
    timeout_seconds: float = Field(default=60.0, ge=1.0)
    max_retries: int = Field(default=2, ge=0)
    max_requests_per_minute: int = Field(default=30, ge=1)
    max_requests_per_day: int | None = Field(default=None, ge=1)
    max_tokens_per_minute: int = Field(default=30_000, ge=100)
    max_tokens_per_day: int | None = Field(default=None, ge=100)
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
    """Global per-video engineering budgets across all providers and retries.

    Initial targets (configurable; not guaranteed provider free-tier limits):
    - max_llm_calls_per_generation: optional (disabled by default)
    - max_total_tokens_per_generation: 100,000
    """

    max_total_tokens_per_generation: int = Field(default=100_000, ge=500)
    max_llm_calls_per_generation: int | None = Field(default=None, ge=1)
    # Additional bounded budget only while translating an already-built storyboard.
    max_localization_llm_calls: int = Field(default=0, ge=0, le=20)
    max_localization_tokens: int = Field(default=20_000, ge=0, le=40_000)


class RouterConfig(BaseModel):
    """Full parsed YAML configuration for multi-provider free-tier LLM routing."""

    free_only_mode: bool = False
    free_tier_allowlist: dict[str, list[str]] = Field(default_factory=dict)
    providers: dict[str, ProviderConfig] = Field(default_factory=dict)
    routing: dict[str, RoutingRule] = Field(default_factory=dict)
    budgets: BudgetConfig = Field(default_factory=BudgetConfig)

    def is_model_allowed_free(self, provider_name: str, model_name: str) -> tuple[bool, str | None]:
        """Enforce strict free-only allowlist & block remote paid local_openai endpoints."""
        if not self.free_only_mode:
            return True, None
        pcfg = self.providers.get(provider_name)
        if pcfg is not None and not pcfg.is_free_tier:
            return (
                False,
                f"Provider '{provider_name}' is not marked is_free_tier=true (blocked by free_only_mode).",
            )
        # Prevent local_openai / remote openai_compatible from silently pointing at a paid remote endpoint
        if pcfg is not None and (
            provider_name == "local_openai"
            or (pcfg.adapter == "openai_compatible" and pcfg.base_url.lower().startswith(("http://", "https://")))
        ):
            from urllib.parse import urlparse
            host = (urlparse(pcfg.base_url).hostname or "").lower()
            if host not in {"localhost", "127.0.0.1", "::1"}:
                return (
                    False,
                    f"Provider '{provider_name}' targets non-local host '{host}' (blocked by free_only_mode).",
                )
        # If an explicit allowlist is configured, verify exact provider & model combination
        if self.free_tier_allowlist:
            allowed_models = self.free_tier_allowlist.get(provider_name)
            if allowed_models is None:
                return (
                    False,
                    f"Provider '{provider_name}' is not in free_tier_allowlist (blocked by free_only_mode).",
                )
            if allowed_models and "*" not in allowed_models and model_name not in allowed_models:
                return (
                    False,
                    f"Model '{model_name}' on provider '{provider_name}' is not in free_tier_allowlist.",
                )
        return True, None


def load_router_config(path: Path | str) -> RouterConfig:
    """Load provider configuration without exposing invalid values or credentials."""
    try:
        return _parse_router_config(path)
    except (OSError, ValueError, TypeError, AttributeError, yaml.YAMLError) as exc:
        raise LLMNotConfiguredError("The provider configuration is missing or invalid. Check config/llm_providers.yaml.") from None


def _parse_router_config(path: Path | str) -> RouterConfig:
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
    free_only_mode = bool(raw.get("free_only_mode", True))
    raw_allowlist = raw.get("free_tier_allowlist") or {}
    free_tier_allowlist: dict[str, list[str]] = {
        str(k): [str(m) for m in (v or [])]
        for k, v in raw_allowlist.items()
    }
    return RouterConfig(
        free_only_mode=free_only_mode,
        free_tier_allowlist=free_tier_allowlist,
        providers=providers,
        routing=routing,
        budgets=budgets,
    )
