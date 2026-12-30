"""Provider registry isolating credentials and loading YAML-configured adapters."""

from __future__ import annotations

import os
from dataclasses import dataclass

import httpx

from backend.config import Settings
from backend.intelligence.capabilities import ProviderConfig, RouterConfig, load_router_config
from backend.intelligence.provider import LLMProvider
from backend.intelligence.providers.gemini_provider import GeminiProvider
from backend.intelligence.providers.groq_provider import GroqProvider
from backend.intelligence.providers.openai_compatible import OpenAICompatibleProvider


@dataclass
class RegisteredProvider:
    """Metadata and optional live instance for a named provider (never exposes API keys)."""

    name: str
    config: ProviderConfig
    provider: LLMProvider | None
    available: bool
    reason: str | None = None


class ProviderRegistry:
    """Manages registered LLM providers independently so one missing key never breaks others."""

    def __init__(self, router_config: RouterConfig) -> None:
        self._config = router_config
        self._entries: dict[str, RegisteredProvider] = {}

    @property
    def config(self) -> RouterConfig:
        return self._config

    def register(
        self,
        name: str,
        provider: LLMProvider,
        config: ProviderConfig | None = None,
    ) -> None:
        cfg = config or ProviderConfig(
            name=name,
            enabled=True,
            adapter=provider.provider_name,
            base_url="custom",
            model=provider.model_name,
        )
        self._entries[name] = RegisteredProvider(
            name=name,
            config=cfg,
            provider=provider,
            available=True,
            reason=None,
        )

    def get(self, name: str) -> RegisteredProvider | None:
        return self._entries.get(name)

    def availability_snapshot(self) -> dict[str, dict]:
        """Return safe provider status metadata with ZERO credential leakage."""
        return {
            name: {
                "enabled": entry.config.enabled,
                "adapter": entry.config.adapter,
                "model": entry.provider.model_name if entry.provider else entry.config.model,
                "available": entry.available,
                "reason": entry.reason,
            }
            for name, entry in self._entries.items()
        }

    def routing_snapshot(self) -> dict[str, dict]:
        return {
            task: {"primary": rule.primary, "fallbacks": list(rule.fallbacks)}
            for task, rule in self._config.routing.items()
        }

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        *,
        transports: dict[str, httpx.AsyncBaseTransport] | None = None,
    ) -> ProviderRegistry:
        router_cfg = load_router_config(settings.llm_router_config)
        registry = cls(router_cfg)
        transport_map = transports or {}

        for name, pcfg in router_cfg.providers.items():
            # Never transmit a user-supplied key to a configurable third-party URL.
            byok_endpoints = {"groq": "https://api.groq.com/openai/v1", "gemini": "https://generativelanguage.googleapis.com/v1beta/openai"}
            if settings.byok_active and (
                pcfg.adapter not in byok_endpoints or pcfg.base_url.rstrip("/") != byok_endpoints[pcfg.adapter]
            ):
                registry._entries[name] = RegisteredProvider(name, pcfg, None, False, "Only user-supplied Groq and Gemini keys are available in BYOK mode.")
                continue
            if not pcfg.enabled:
                registry._entries[name] = RegisteredProvider(
                    name=name,
                    config=pcfg,
                    provider=None,
                    available=False,
                    reason="Disabled in router config.",
                )
                continue

            if pcfg.adapter not in {"groq", "gemini", "openai_compatible"}:
                registry._entries[name] = RegisteredProvider(name, pcfg, None, False, "Unsupported provider adapter.")
                continue

            api_key = _resolve_api_key(pcfg, settings)
            model = _resolve_model(pcfg, settings)
            transport = transport_map.get(name)

            if not model:
                registry._entries[name] = RegisteredProvider(
                    name=name,
                    config=pcfg,
                    provider=None,
                    available=False,
                    reason=f"No model configured (set {pcfg.model_env or 'model in YAML'}).",
                )
                continue

            if not api_key and pcfg.adapter in {"groq", "gemini"}:
                registry._entries[name] = RegisteredProvider(
                    name=name,
                    config=pcfg,
                    provider=None,
                    available=False,
                    reason="No user-supplied API key." if settings.byok_active else f"Missing credential env var '{pcfg.api_key_env}'.",
                )
                continue

            if pcfg.adapter == "groq":
                assert api_key is not None
                provider: LLMProvider = GroqProvider(
                    api_key=api_key,
                    model=model,
                    base_url=pcfg.base_url,
                    timeout_seconds=pcfg.timeout_seconds,
                    max_retries=pcfg.max_retries,
                    capabilities=pcfg.capabilities,
                    transport=transport,
                    name=name,
                )
            elif pcfg.adapter == "gemini":
                assert api_key is not None
                provider = GeminiProvider(
                    api_key=api_key,
                    model=model,
                    base_url=pcfg.base_url,
                    timeout_seconds=pcfg.timeout_seconds,
                    max_retries=pcfg.max_retries,
                    capabilities=pcfg.capabilities,
                    transport=transport,
                    name=name,
                )
            else:
                provider = OpenAICompatibleProvider(
                    name=name,
                    base_url=pcfg.base_url,
                    model=model,
                    api_key=api_key,
                    timeout_seconds=pcfg.timeout_seconds,
                    max_retries=pcfg.max_retries,
                    capabilities=pcfg.capabilities,
                    transport=transport,
                )

            registry._entries[name] = RegisteredProvider(
                name=name,
                config=pcfg,
                provider=provider,
                available=True,
            )

        return registry


def _resolve_api_key(pcfg: ProviderConfig, settings: Settings) -> str | None:
    if settings.byok_active:
        return {"groq": settings.groq_api_key, "gemini": settings.gemini_api_key}.get(pcfg.adapter)
    if pcfg.api_key_env == "GROQ_API_KEY" and settings.groq_api_key:
        return settings.groq_api_key
    if pcfg.api_key_env == "GEMINI_API_KEY" and settings.gemini_api_key:
        return settings.gemini_api_key
    if pcfg.api_key_env == "LLM_API_KEY" and settings.llm_api_key:
        return settings.llm_api_key
    if pcfg.api_key_env:
        val = os.getenv(pcfg.api_key_env)
        return val.strip() if val and val.strip() else None
    return None


def _resolve_model(pcfg: ProviderConfig, settings: Settings) -> str:
    if pcfg.model_env == "GEMINI_MODEL" and settings.gemini_model:
        return settings.gemini_model
    if pcfg.model_env == "LLM_MODEL" and settings.llm_model:
        return settings.llm_model
    if pcfg.model_env:
        val = os.getenv(pcfg.model_env)
        if val and val.strip():
            return val.strip()
    return pcfg.model.strip()
