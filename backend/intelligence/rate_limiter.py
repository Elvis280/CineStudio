"""Per-provider sliding-window rate limiter and cooldown tracking."""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass, field


@dataclass
class _ProviderWindow:
    max_rpm: int
    max_tpm: int
    requests: deque[float] = field(default_factory=deque)
    tokens: deque[tuple[float, int]] = field(default_factory=deque)
    cooldown_until: float = 0.0

    def _prune(self, now: float) -> None:
        cutoff = now - 60.0
        while self.requests and self.requests[0] < cutoff:
            self.requests.popleft()
        while self.tokens and self.tokens[0][0] < cutoff:
            self.tokens.popleft()

    def can_reserve(self, estimated_tokens: int, now: float) -> tuple[bool, str | None]:
        self._prune(now)
        if now < self.cooldown_until:
            remaining = self.cooldown_until - now
            return False, f"Provider cooling down for {remaining:.1f}s after rate limit."
        if len(self.requests) >= self.max_rpm:
            return False, f"Provider RPM limit reached ({self.max_rpm}/min)."
        used_tokens = sum(t for _, t in self.tokens)
        if used_tokens + estimated_tokens > self.max_tpm:
            return False, f"Provider TPM limit reached ({used_tokens}+{estimated_tokens} > {self.max_tpm}/min)."
        return True, None


class ProviderRateLimiter:
    """Tracks RPM, TPM, and cooldown windows independently for each provider."""

    def __init__(self) -> None:
        self._windows: dict[str, _ProviderWindow] = {}

    def configure_provider(self, name: str, *, max_rpm: int, max_tpm: int) -> None:
        self._windows[name] = _ProviderWindow(max_rpm=max_rpm, max_tpm=max_tpm)

    def try_reserve(self, name: str, estimated_tokens: int) -> tuple[bool, str | None]:
        window = self._windows.get(name)
        if window is None:
            return True, None
        now = time.monotonic()
        ok, reason = window.can_reserve(estimated_tokens, now)
        if not ok:
            return False, reason
        window.requests.append(now)
        window.tokens.append((now, max(0, estimated_tokens)))
        return True, None

    def reconcile(self, name: str, *, estimated_tokens: int, actual_tokens: int) -> None:
        window = self._windows.get(name)
        if window is None:
            return
        now = time.monotonic()
        delta = actual_tokens - estimated_tokens
        if delta > 0:
            window.tokens.append((now, delta))

    def set_cooldown(self, name: str, seconds: float) -> None:
        window = self._windows.get(name)
        if window is None:
            return
        window.cooldown_until = max(window.cooldown_until, time.monotonic() + max(0.0, seconds))
