"""Centralized per-provider/model quota manager (RPM, RPD, TPM, TPD, headers, SQLite persistence).

Preserves the existing ProviderRateLimiter class name and method signatures for full
backward compatibility while adding:
- async-safe concurrency locking (asyncio.Lock)
- persistent SQLite-backed daily & minute windows
- provider-reported rate-limit header ingestion
- estimated token reservation & reconciliation against actual usage
- remaining quota snapshot telemetry
"""

from __future__ import annotations

import asyncio
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
from typing import Any, Mapping

from backend.storage.database import RepositoryDatabase


def _utc_minute_key(now_dt: datetime | None = None) -> str:
    dt = now_dt or datetime.now(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M")


def _utc_day_key(now_dt: datetime | None = None) -> str:
    dt = now_dt or datetime.now(timezone.utc)
    return dt.strftime("%Y-%m-%d")


@dataclass
class _ProviderWindow:
    max_rpm: int
    max_tpm: int
    max_rpd: int | None = None
    max_tpd: int | None = None
    requests: deque[float] = field(default_factory=deque)
    tokens: deque[tuple[float, int]] = field(default_factory=deque)
    cooldown_until: float = 0.0
    reported_remaining_requests: int | None = None
    reported_remaining_tokens: int | None = None
    reported_updated_at: float = 0.0

    def _prune(self, now: float) -> None:
        cutoff = now - 60.0
        while self.requests and self.requests[0] < cutoff:
            self.requests.popleft()
        while self.tokens and self.tokens[0][0] < cutoff:
            self.tokens.popleft()

    def can_reserve(
        self,
        estimated_tokens: int,
        now: float,
        *,
        persisted_day_reqs: int = 0,
        persisted_day_toks: int = 0,
    ) -> tuple[bool, str | None]:
        self._prune(now)
        if now < self.cooldown_until:
            remaining = self.cooldown_until - now
            return False, f"Provider cooling down for {remaining:.1f}s after rate limit."
        if len(self.requests) >= self.max_rpm:
            return False, f"Provider RPM limit reached ({self.max_rpm}/min)."
        used_tokens = sum(t for _, t in self.tokens)
        if used_tokens + estimated_tokens > self.max_tpm:
            return False, f"Provider TPM limit reached ({used_tokens}+{estimated_tokens} > {self.max_tpm}/min)."
        if self.max_rpd is not None and persisted_day_reqs >= self.max_rpd:
            return False, f"Provider RPD limit reached ({persisted_day_reqs}/{self.max_rpd} today)."
        if self.max_tpd is not None and persisted_day_toks + estimated_tokens > self.max_tpd:
            return (
                False,
                f"Provider TPD limit reached ({persisted_day_toks}+{estimated_tokens} > {self.max_tpd} today).",
            )
        if (
            self.reported_remaining_requests is not None
            and (now - self.reported_updated_at) < 30.0
            and self.reported_remaining_requests <= 0
        ):
            return False, "Provider-reported remaining requests exhausted."
        if (
            self.reported_remaining_tokens is not None
            and (now - self.reported_updated_at) < 30.0
            and self.reported_remaining_tokens < estimated_tokens
        ):
            return (
                False,
                f"Provider-reported remaining tokens insufficient ({self.reported_remaining_tokens} < {estimated_tokens}).",
            )
        return True, None


class ProviderRateLimiter:
    """Centralized quota manager tracking RPM, RPD, TPM, TPD, cooldowns & headers."""

    def __init__(self, database: RepositoryDatabase | None = None) -> None:
        self._windows: dict[str, _ProviderWindow] = {}
        self._db = database
        self._lock = asyncio.Lock()

    def attach_database(self, database: RepositoryDatabase | None) -> None:
        self._db = database

    def configure_provider(
        self,
        name: str,
        *,
        max_rpm: int,
        max_tpm: int,
        max_rpd: int | None = None,
        max_tpd: int | None = None,
    ) -> None:
        self._windows[name] = _ProviderWindow(
            max_rpm=max_rpm,
            max_tpm=max_tpm,
            max_rpd=max_rpd,
            max_tpd=max_tpd,
        )

    def _window_key(self, provider: str, model: str | None) -> tuple[str, _ProviderWindow | None]:
        if model and f"{provider}:{model}" in self._windows:
            return f"{provider}:{model}", self._windows[f"{provider}:{model}"]
        return provider, self._windows.get(provider)

    def try_reserve(
        self,
        name: str,
        estimated_tokens: int,
        *,
        model: str = "",
    ) -> tuple[bool, str | None]:
        _, window = self._window_key(name, model)
        if window is None:
            return True, None
        now = time.monotonic()
        day_reqs = 0
        day_toks = 0
        day_key = _utc_day_key()
        if self._db is not None:
            day_reqs, day_toks = self._db.get_quota_usage(
                provider=name, model=model or "*", window_type="day", window_key=day_key
            )
        ok, reason = window.can_reserve(
            estimated_tokens,
            now,
            persisted_day_reqs=day_reqs,
            persisted_day_toks=day_toks,
        )
        if not ok:
            return False, reason
        if self._db is not None:
            stamp = datetime.now(timezone.utc)
            key, _ = self._window_key(name, model)
            ok, why = self._db.reserve_quota_atomic(
                provider=name, model=model or "*", day_key=_utc_day_key(stamp),
                minute_key=_utc_minute_key(stamp), previous_minute_key=_utc_minute_key(stamp-timedelta(minutes=1)),
                estimated_tokens=estimated_tokens, max_rpm=window.max_rpm,max_tpm=window.max_tpm,
                max_rpd=window.max_rpd,max_tpd=window.max_tpd,aggregate_provider=key==name)
            if not ok:
                return False,why
        window.requests.append(now)
        window.tokens.append((now, max(0, estimated_tokens)))
        return True, None

    async def try_reserve_async(
        self,
        name: str,
        estimated_tokens: int,
        *,
        model: str = "",
    ) -> tuple[bool, str | None]:
        """Concurrency-safe reservation guarded by asyncio.Lock."""
        async with self._lock:
            return self.try_reserve(name, estimated_tokens, model=model)

    def reconcile(
        self,
        name: str,
        *,
        estimated_tokens: int,
        actual_tokens: int,
        model: str = "",
    ) -> None:
        _, window = self._window_key(name, model)
        if window is None:
            return
        now = time.monotonic()
        delta = actual_tokens - estimated_tokens
        if delta > 0:
            window.tokens.append((now, delta))
        if self._db is not None and delta != 0:
            self._db.increment_quota_usage(
                provider=name,
                model=model or "*",
                window_type="day",
                window_key=_utc_day_key(),
                requests_delta=0,
                tokens_delta=delta,
            )

    def set_cooldown(self, name: str, seconds: float, *, model: str = "") -> None:
        _, window = self._window_key(name, model)
        if window is None:
            return
        window.cooldown_until = max(window.cooldown_until, time.monotonic() + max(0.0, seconds))

    def ingest_rate_limit_headers(
        self,
        name: str,
        headers: Mapping[str, str],
        *,
        model: str = "",
    ) -> None:
        """Ingest provider rate-limit headers safely (handles Groq/OpenAI/Gemini/missing formats)."""
        _, window = self._window_key(name, model)
        if window is None or not headers:
            return
        lower = {k.lower(): v for k, v in headers.items()}
        now = time.monotonic()
        rem_req = lower.get("x-ratelimit-remaining-requests")
        rem_tok = lower.get("x-ratelimit-remaining-tokens")
        retry_after = lower.get("retry-after")
        reset_req = lower.get("x-ratelimit-reset-requests")

        def _parse_duration_seconds(val: str) -> float | None:
            import re
            s = val.strip().lower()
            try:
                return float(s)
            except ValueError:
                pass
            total = 0.0
            matched = False
            for num, unit in re.findall(r"(\d+(?:\.\d+)?)(ms|s|m|h)", s):
                matched = True
                n = float(num)
                if unit == "ms":
                    total += n / 1000.0
                elif unit == "s":
                    total += n
                elif unit == "m":
                    total += n * 60.0
                elif unit == "h":
                    total += n * 3600.0
            return total if matched else None

        if rem_req is not None:
            try:
                window.reported_remaining_requests = int(rem_req)
                window.reported_updated_at = now
            except ValueError:
                pass
        if rem_tok is not None:
            try:
                window.reported_remaining_tokens = int(rem_tok)
                window.reported_updated_at = now
            except ValueError:
                pass
        if retry_after is not None:
            secs = _parse_duration_seconds(retry_after)
            if secs and secs > 0:
                self.set_cooldown(name, secs, model=model)
        elif reset_req is not None and window.reported_remaining_requests == 0:
            secs = _parse_duration_seconds(reset_req)
            if secs and secs > 0:
                self.set_cooldown(name, secs, model=model)

    def quota_snapshot(self, name: str, *, model: str = "") -> dict[str, Any]:
        """Return safe remaining quota telemetry for a provider/model."""
        _, window = self._window_key(name, model)
        if window is None:
            return {"configured": False}
        now = time.monotonic()
        window._prune(now)
        day_reqs, day_toks = (0, 0)
        minute_reqs, minute_toks = len(window.requests), sum(t for _, t in window.tokens)
        if self._db is not None:
            stamp=datetime.now(timezone.utc)
            key,_=self._window_key(name,model)
            mr,mt,day_reqs,day_toks=self._db.quota_usage_windows(provider=name,model=model or "*",
                minute_key=_utc_minute_key(stamp),previous_minute_key=_utc_minute_key(stamp-timedelta(minutes=1)),
                day_key=_utc_day_key(stamp),aggregate_provider=key==name)
            minute_reqs=max(minute_reqs,mr);minute_toks=max(minute_toks,mt)
        return {
            "configured": True,
            "remaining_rpm": max(0, window.max_rpm - minute_reqs),
            "remaining_tpm": max(0, window.max_tpm - minute_toks),
            "remaining_rpd": None if window.max_rpd is None else max(0, window.max_rpd - day_reqs),
            "remaining_tpd": None if window.max_tpd is None else max(0, window.max_tpd - day_toks),
            "day_requests_used": day_reqs,
            "day_tokens_used": day_toks,
            "cooldown_seconds": round(max(0.0, window.cooldown_until - now), 2),
        }
