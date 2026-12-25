"""Which pieces make one read."""
from __future__ import annotations

import asyncio

import pytest

from vexa_meeting_api.machinery.read_log.windows import WINDOW_S, InMemoryStreams, RedisStreams


class Redis:
    """The four commands ``RedisStreams`` uses, over a clock a test moves."""

    def __init__(self):
        self.now, self.kept = 0.0, {}

    def _live(self, key):
        value, ends = self.kept.get(key, (None, 0))
        return value if ends > self.now else None

    async def set(self, key, value, nx=False, ex=None):
        if nx and self._live(key) is not None:
            return None
        self.kept[key] = (value, self.now + ex)
        return True

    async def get(self, key):
        value = self._live(key)
        return value.encode() if value is not None else None

    async def expire(self, key, ex):
        self.kept[key] = (self.kept[key][0], self.now + ex)


def _in_memory():
    at = [0.0]
    return InMemoryStreams(clock=lambda: at[0]), lambda s: at.__setitem__(0, at[0] + s)


def _in_redis():
    redis = Redis()
    return RedisStreams(redis), lambda s: setattr(redis, "now", redis.now + s)


@pytest.mark.parametrize("make", [_in_memory, _in_redis])
def test_a_stream_is_one_row_until_it_rests(make):
    streams, wait = make()

    async def go():
        assert await streams.row_of("s", "a") == "a"
        assert await streams.row_of("s", "b") == "a", "not written yet: the same row, tried again"
        await streams.written("s", "a")
        for _ in range(3):                                   # longer than a window in all, never at rest that long
            wait(WINDOW_S - 1)
            assert await streams.row_of("s", "c") is None
        assert await streams.row_of("other", "d") == "d"
        wait(WINDOW_S + 1)
        assert await streams.row_of("s", "e") == "e"

    asyncio.run(go())


def test_without_redis_every_piece_gets_a_row():
    class Down:
        async def set(self, *a, **k):
            raise ConnectionError

    async def go():
        streams = RedisStreams(Down())
        assert [await streams.row_of("s", i) for i in ("a", "b")] == ["a", "b"]
        await streams.written("s", "a")

    asyncio.run(go())
