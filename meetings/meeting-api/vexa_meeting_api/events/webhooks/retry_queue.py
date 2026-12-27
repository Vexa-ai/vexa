"""Failed deliveries waiting for another try: the Redis lists, the entry they hold, the backoff schedule."""
from __future__ import annotations

import json
import time
from typing import Any, Dict, Optional

RETRY_QUEUE_KEY = "webhook:retry_queue"
# An entry sits here while a sweep is sending it, so a crash mid-send leaves it recoverable.
PROCESSING_KEY = "webhook:retry_processing"
# Entries that ran out of schedule or age, or were refused: kept so a lost delivery can be seen.
DEAD_LETTER_KEY = "webhook:dead_letter"
DEAD_LETTER_MAX = 1000

# Seconds to wait before retry 1, 2, 3, 4. With the first send that is five attempts in all.
BACKOFF_SCHEDULE = [60, 300, 1800, 7200]
MAX_AGE_SECONDS = 86400
# The same start, then on through most of the day an entry may live: for an event nobody else can give again.
DAY_LONG_SCHEDULE = [*BACKOFF_SCHEDULE, 21600, 43200]


class RetryQueue:
    """One Redis list of entries `{url, payload, webhook_secret, label, attempt, next_retry_at, created_at, metadata?}`."""

    def __init__(self, redis: Any, key: str = RETRY_QUEUE_KEY):
        self.redis = redis
        self.key = key

    async def enqueue(
        self,
        url: str,
        envelope: Dict[str, Any],
        webhook_secret: Optional[str] = None,
        label: str = "",
        metadata: Optional[Dict[str, Any]] = None,
        now: Optional[float] = None,
    ) -> None:
        """Queue a delivery whose first send failed; its first retry is due `BACKOFF_SCHEDULE[0]` from now."""
        ts = time.time() if now is None else now
        entry = {
            "url": url,
            "payload": envelope,
            "webhook_secret": webhook_secret,
            "label": label,
            "attempt": 0,
            "next_retry_at": ts + BACKOFF_SCHEDULE[0],  # first retry after the 1st backoff
            "created_at": ts,
        }
        if metadata:
            entry["metadata"] = metadata
        await self.redis.rpush(self.key, json.dumps(entry))

    async def depth(self) -> int:
        """How many deliveries are waiting."""
        return await self.redis.llen(self.key)
