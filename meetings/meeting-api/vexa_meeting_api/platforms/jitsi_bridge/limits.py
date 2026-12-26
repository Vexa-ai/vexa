"""What one outside sender may put in. The size of a message is always bounded, so that one cannot fill the process;
the number of messages is the operator's switch, and off until set."""
from __future__ import annotations

import os
from typing import Callable

#: Sound is under 3 KB a message; the bridge's lists of streams grow with the room.
MAX_MESSAGE_BYTES = 64 * 1024
#: How often an open socket says that it is there, and asks whether its meeting still is.
ALIVE_SEC = 15.0
#: How long the stream outlives its last write.
STREAM_TTL_SEC = 600

RATE_ENV = "VEXA_JITSI_BRIDGE_MAX_MESSAGES_PER_SEC"


def max_messages_per_sec() -> int:
    """0 is no limit. One speaking participant sends about 50 messages a second."""
    return read_max_messages(os.getenv(RATE_ENV) or "")


def read_max_messages(raw: str) -> int:
    raw = raw.strip() or "0"
    if not raw.isdecimal():
        raise ValueError(f"{RATE_ENV} must be a whole number, 0 for no limit")
    return int(raw)


class Pace:
    """A bucket of two seconds' worth, refilled at the limit."""

    def __init__(self, per_sec: int, clock: Callable[[], float]) -> None:
        self._per_sec, self._clock = per_sec, clock
        self._tokens, self._last = 2.0 * per_sec, clock()

    def allows(self) -> bool:
        if not self._per_sec:
            return True
        now = self._clock()
        self._tokens = min(2.0 * self._per_sec, self._tokens + (now - self._last) * self._per_sec)
        self._last = now
        if self._tokens < 1:
            return False
        self._tokens -= 1
        return True
