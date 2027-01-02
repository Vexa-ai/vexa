"""What may be known a little too late, kept in this process for some seconds, so that the database is not asked each time.

Never for "used once": two processes would each say yes. That is asked of the database (core_use_once).
"""

import threading
import time
from typing import Any


class Memory:
    def __init__(self, seconds: float, most: int = 20000):
        self.seconds, self.most = seconds, most
        self.lock = threading.Lock()
        self.kept: dict = {}        # key -> (until when, what), the oldest first

    def get(self, key) -> Any:
        kept = self.kept.get(key)       # without the lock, for threads that look often would queue at it for seconds. What is kept is put there whole
        if kept is None:                # `keep` may have it out for a moment. Inside a write that must not look like nothing: a second question there is a fault
            with self.lock: kept = self.kept.get(key, (0, None))
        until, value = kept
        return value if time.monotonic() < until else None

    def keep(self, key, value) -> None:
        with self.lock:
            self.kept.pop(key, None)
            if len(self.kept) >= self.most: del self.kept[next(iter(self.kept))]
            self.kept[key] = (time.monotonic() + self.seconds, value)

    def forget(self, key) -> None:
        with self.lock: self.kept.pop(key, None)
