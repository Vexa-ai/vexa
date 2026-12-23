"""How many chat posts one meeting takes: a fixed number per window, counted across every caller
and every replica.
"""
from __future__ import annotations

import math
import time
from typing import Any, Callable, Optional

#: A meeting takes at most this many chat posts in each ``CHAT_WINDOW_SEC``-second window. A person
#: typing, or an agent answering in turn, stays far below it; a loop posting into the room does not.
CHAT_POSTS_PER_WINDOW = 10
CHAT_WINDOW_SEC = 10


class ChatRateLimit:
    """Counts a meeting's posts in fixed ``window``-second windows and refuses past ``limit``.

    In Redis when the store is a Redis client (one ``INCR`` per post on the window's own key, which
    expires with it, so every meeting-api replica draws on the same count), else in this process.
    ``prefix`` names the count: chat's is the default; the speak route keeps its own
    (``bots.commands.speak.SPEAK_RATE_PREFIX``), so neither draws on the other's.
    """

    PREFIX = "chat:rate:meeting:"

    def __init__(self, store: Any = None, *, limit: int = CHAT_POSTS_PER_WINDOW,
                 window: int = CHAT_WINDOW_SEC, clock: Optional[Callable[[], float]] = None,
                 prefix: str = PREFIX) -> None:
        if limit <= 0 or window <= 0:
            raise ValueError("limit and window must be > 0")
        self.prefix = prefix
        self._redis = store if store is not None and hasattr(store, "pipeline") else None
        self.limit = limit
        self.window = window
        self._clock = clock or time.time
        self._counts: dict[str, tuple[int, int]] = {}

    async def take(self, meeting_id: Any) -> Optional[int]:
        """Count one post for the meeting. ``None`` when it is within the limit, else the whole
        seconds until the window turns (the ``Retry-After``)."""
        now = self._clock()
        slot = int(now // self.window)
        key = str(meeting_id)
        if self._redis is not None:
            redis_key = f"{self.prefix}{key}:{slot}"
            async with self._redis.pipeline(transaction=True) as pipe:
                pipe.incr(redis_key)
                pipe.expire(redis_key, self.window + 1)
                count, _ = await pipe.execute()
        else:
            self._counts = {k: v for k, v in self._counts.items() if v[0] == slot}
            count = self._counts.get(key, (slot, 0))[1] + 1
            self._counts[key] = (slot, count)
        if int(count) <= self.limit:
            return None
        return max(1, math.ceil((slot + 1) * self.window - now))
