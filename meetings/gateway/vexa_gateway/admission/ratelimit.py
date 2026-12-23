"""The per-user token bucket: a valid key may not fire unlimited requests.

One token per request, a 429 when the user's bucket is empty. It counts by the resolved user, so a
person's keys share one bucket. No limiter given to ``create_app`` means no limit.
"""
from __future__ import annotations

import os
import time
from typing import Callable, Dict, Optional

from vexa_gateway import declared_settings

#: What an on/off setting may say for "on", the same for this limiter and the address guard.
_ENV_TRUTHY = frozenset(("1", "true", "yes", "on"))


def env_truthy(raw: str | None) -> bool:
    """True iff ``raw`` (stripped, lowercased) is one of ``1/true/yes/on``; ``None`` → False."""
    return raw is not None and raw.strip().lower() in _ENV_TRUTHY


class _Bucket:
    """One user's tokens and when they were last refilled."""
    __slots__ = ("tokens", "last")

    def __init__(self, tokens: float, last: float):
        self.tokens = tokens
        self.last = last


class PerUserRateLimiter:
    """A per-key token bucket. ``allow(key)`` consumes one token, returning False when empty."""

    def __init__(self, *, capacity: float, refill_per_sec: float,
                 clock: Optional[Callable[[], float]] = None):
        if capacity <= 0 or refill_per_sec < 0:
            raise ValueError("capacity must be > 0 and refill_per_sec >= 0")
        self._capacity = float(capacity)
        self._refill = float(refill_per_sec)
        self._clock = clock or time.monotonic
        self._buckets: Dict[str, _Bucket] = {}

    def allow(self, key: str, cost: float = 1.0) -> bool:
        """Take ``cost`` tokens from ``key``'s bucket; False when it holds fewer."""
        now = self._clock()
        b = self._buckets.get(key)
        if b is None:
            b = _Bucket(self._capacity, now)
            self._buckets[key] = b
        # Refill for the elapsed time, capped at capacity.
        b.tokens = min(self._capacity, b.tokens + (now - b.last) * self._refill)
        b.last = now
        if b.tokens >= cost:
            b.tokens -= cost
            return True
        return False


def rate_limiter_from_env(getenv: Callable[[str, str], str] = None) -> Optional["PerUserRateLimiter"]:
    """Build the production limiter from env (generous per-user defaults), or ``None`` when disabled.

    ``GATEWAY_RATE_LIMIT_DISABLED`` truthy means none. Else each user has ``GATEWAY_RATE_LIMIT_BURST``
    tokens (default 120), refilled at ``GATEWAY_RATE_LIMIT_RPS`` a second (default 40).
    """
    g = getenv or os.getenv
    if env_truthy(g("GATEWAY_RATE_LIMIT_DISABLED", "")):
        return None
    env = {key: g(key, "") for key in ("GATEWAY_RATE_LIMIT_BURST", "GATEWAY_RATE_LIMIT_RPS")}
    return PerUserRateLimiter(capacity=declared_settings.number("GATEWAY_RATE_LIMIT_BURST", 120.0, env),
                              refill_per_sec=declared_settings.number("GATEWAY_RATE_LIMIT_RPS", 40.0, env))
