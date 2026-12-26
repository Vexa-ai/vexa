"""How many link reads one person holds open at once. A read is long, so without a limit one
person's retries could take every database connection.
"""
from __future__ import annotations

import time
import uuid
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Callable

#: The open reads one person may hold.
LINK_PER_USER = 2
#: Seconds after which a slot nobody gave back (a replica died) frees itself.
LINK_OPEN_TTL_S = 60


class TooManyOpenReads(Exception):
    """The person already holds `LINK_PER_USER` open reads, or Redis could not count them."""


class OpenReads:
    """Slots per person, counted in Redis (`link:open:<user_id>`, a sorted set of per-read
    tokens scored by their expiry) so every replica sees them. With no Redis they are counted
    in this process."""

    def __init__(self, counter: Any = None, *, clock: Callable[[], float] = time.time) -> None:
        self._counter = counter
        self._clock = clock
        self._local: dict[str, int] = {}

    @asynccontextmanager
    async def slot(self, user_id: int) -> AsyncIterator[None]:
        """Hold one slot for the length of a read. Raises `TooManyOpenReads`."""
        held = await self._open(user_id)
        try:
            yield
        finally:
            await self._close(held)

    async def _open(self, user_id: int) -> "tuple[str, str]":
        """Take a slot: drop expired tokens, add this one, count, all in one transaction. Over
        the limit the token is taken back and the read refused, so two racing opens may both be
        refused and are never both admitted. A refused open moves no expiry. A Redis that does
        not answer refuses."""
        key = f"link:open:{user_id}"
        token = uuid.uuid4().hex
        if self._counter is None:
            if self._local.get(key, 0) >= LINK_PER_USER:
                raise TooManyOpenReads()
            self._local[key] = self._local.get(key, 0) + 1
            return key, token
        now = self._clock()
        try:
            async with self._counter.pipeline(transaction=True) as pipe:
                pipe.zremrangebyscore(key, "-inf", now)
                pipe.zadd(key, {token: now + LINK_OPEN_TTL_S})
                pipe.zcard(key)
                pipe.expire(key, LINK_OPEN_TTL_S * 2)
                _, _, held, _ = await pipe.execute()
        except Exception as e:  # noqa: BLE001 — cannot count: refuse
            raise TooManyOpenReads() from e
        if int(held) > LINK_PER_USER:
            await self._close((key, token))
            raise TooManyOpenReads()
        return key, token

    async def _close(self, slot: "tuple[str, str]") -> None:
        """Give the slot back. If that fails, the token's expiry ends it."""
        key, token = slot
        if self._counter is None:
            self._local[key] = max(0, self._local.get(key, 0) - 1)
            return
        try:
            await self._counter.zrem(key, token)
        except Exception:  # noqa: BLE001 — the token's expiry ends a slot no one could give back
            pass
