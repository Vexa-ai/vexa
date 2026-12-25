"""How many requests run at once, and what happens to the next one."""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from typing import AsyncIterator, Literal, Optional

from fastapi import HTTPException

from vexa_transcription.settings import LoadSettings

logger = logging.getLogger(__name__)

Tier = Literal["realtime", "deferred"]


class Slots:
    """`max_active` requests run. Live meetings come first: a `deferred` request never takes the last
    `realtime_reserved` slots. Every count changes on the event loop with no wait in between, so no lock."""

    def __init__(self, load: LoadSettings) -> None:
        self._load = load
        self._free = asyncio.Semaphore(load.max_active)
        self.active = {"realtime": 0, "deferred": 0}
        self.waiting = 0
        self._deferred_waiting = 0

    @asynccontextmanager
    async def take(self, tier: Tier) -> AsyncIterator[None]:
        """Hold one slot for the block and give it back however the block ends. 503 with `Retry-After`
        when the tier has no room, when busy under `fail_fast`, or when `max_waiting` already wait. A deferred
        request that waits keeps its place in the tier's room, so it never waits for a slot it may not use."""
        self._admit(tier)
        deferred = int(tier == "deferred")
        self.waiting += 1
        self._deferred_waiting += deferred
        try:
            await self._free.acquire()
        finally:
            self.waiting -= 1
            self._deferred_waiting -= deferred
        self.active[tier] += 1
        try:
            yield
        finally:
            self.active[tier] -= 1
            self._free.release()

    def _admit(self, tier: Tier) -> None:
        if tier == "deferred" and not self._room_for_deferred():
            raise self._busy("Deferred tier is out of capacity. Please retry later.")
        if self._load.fail_fast and (self._free.locked() or self.waiting > 0):
            raise self._busy("Service busy. Please retry later.")
        if self.waiting >= self._load.max_waiting:
            logger.warning(f"Queue full ({self.waiting}/{self._load.max_waiting}). Rejecting request with 503.")
            raise self._busy("Service temporarily overloaded. Please retry later.")

    def _room_for_deferred(self) -> bool:
        limit = max(0, self._load.max_active - self._load.realtime_reserved)
        return (self.active["deferred"] + self._deferred_waiting < limit
                and sum(self.active.values()) < self._load.max_active)

    def _busy(self, why: str) -> HTTPException:
        return HTTPException(status_code=503, detail=why,
                             headers={"Retry-After": str(max(1, self._load.retry_after_s))})


def read_tier(value: Optional[str]) -> Tier:
    """`deferred` when the request says so; anything else is `realtime`."""
    return "deferred" if (value or "").strip().lower() == "deferred" else "realtime"
