"""Which row a piece belongs to, for a read that arrives in many requests.

A player asks for a recording range by range, and a live subscription is authorised again every few seconds.
Each piece names its stream; the first gives the stream its row's id, and the ones after it find that the row is
written. A stream ends when no piece came for ``WINDOW_S``; the next piece begins a new row.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Callable, Optional, Protocol

log = logging.getLogger("meeting_api.read_log")

#: Longer than a paused player or a gateway that asks again every five minutes.
WINDOW_S = 1800
#: The longest one question to Redis may take before the piece is written as a read of its own.
REDIS_TIMEOUT_S = 1.0
_PREFIX = "read_log:stream:"
_WRITTEN = "written"


class Streams(Protocol):
    async def row_of(self, stream: str, new_id: str) -> Optional[str]:
        """The id to write the stream's row under, or None when the row is written."""
        ...

    async def written(self, stream: str, row_id: str) -> None:
        """The stream's row is stored."""
        ...


class InMemoryStreams:
    """The streams of one process."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._held: dict = {}               # stream -> (id or _WRITTEN, the time it ends)

    async def row_of(self, stream, new_id):
        now = self._clock()
        self._held = {s: held for s, held in self._held.items() if held[1] > now}
        value = self._held.get(stream, (new_id,))[0]
        self._held[stream] = (value, now + WINDOW_S)
        return None if value == _WRITTEN else value

    async def written(self, stream, row_id):
        self._held[stream] = (_WRITTEN, self._clock() + WINDOW_S)


class RedisStreams:
    """The streams of every replica. While Redis cannot answer, each piece gets a row: too many rows, and
    never a read that is missing."""

    def __init__(self, redis) -> None:
        self._redis = redis

    async def row_of(self, stream, new_id):
        try:
            return await asyncio.wait_for(self._row_of(_PREFIX + stream, new_id), REDIS_TIMEOUT_S)
        except Exception as e:  # noqa: BLE001 — an outage of Redis is not a reason to lose a row
            log.warning("read log: Redis did not answer (%s); this piece gets a row of its own", type(e).__name__)
            return new_id

    async def _row_of(self, key: str, new_id: str) -> Optional[str]:
        if await self._redis.set(key, new_id, nx=True, ex=WINDOW_S):
            return new_id
        value = await self._redis.get(key)
        value = value.decode() if isinstance(value, bytes) else value
        if value == _WRITTEN:
            await self._redis.expire(key, WINDOW_S)
            return None
        return value or new_id

    async def written(self, stream, row_id):
        try:
            await asyncio.wait_for(self._redis.set(_PREFIX + stream, _WRITTEN, ex=WINDOW_S), REDIS_TIMEOUT_S)
        except Exception as e:  # noqa: BLE001 — the row is stored; the next piece writes the same id again
            log.warning("read log: Redis did not answer (%s)", type(e).__name__)
