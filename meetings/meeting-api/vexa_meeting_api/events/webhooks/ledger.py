"""A person's delivery history: what was sent to their endpoint and how it went. Never a URL or a secret."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

DEFAULT_MAX_PER_USER = 100
LEDGER_KEY_PREFIX = "webhook:deliveries:"

# The only fields a row may hold. A webhook URL can carry a token in its path, so the host alone is kept.
ALLOWED_FIELDS = (
    "event_type", "event_id", "target_host", "outcome",
    "status_code", "attempt", "created_at", "meeting_id",
)


def build_delivery_record(
    *,
    event_type: Optional[str],
    event_id: Optional[str],
    target_host: str,
    outcome: str,
    status_code: Optional[int] = None,
    attempt: int = 0,
    meeting_id: Optional[Any] = None,
    created_at: Optional[str] = None,
) -> Dict[str, Any]:
    """Build one ledger row from a delivery outcome — host only, never the URL or secret."""
    return {
        "event_type": event_type,
        "event_id": event_id,
        "target_host": target_host,
        "outcome": outcome,
        "status_code": status_code,
        "attempt": attempt,
        "meeting_id": meeting_id,
        "created_at": created_at or datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }


def only_allowed_fields(record: Dict[str, Any]) -> Dict[str, Any]:
    """Keep only the allowed fields — whatever the caller passed."""
    return {k: record.get(k) for k in ALLOWED_FIELDS}


class RedisDeliveryLedger:
    """Production adapter: a per-user capped Redis list (LPUSH newest-first + LTRIM to the cap).

    Keyed ``webhook:deliveries:{user_id}``. The redis client is async (``redis.asyncio``); recording
    is best-effort — the caller swallows any error so a ledger outage never fails a delivery."""

    def __init__(self, redis: Any, max_per_user: int = DEFAULT_MAX_PER_USER,
                 key_prefix: str = LEDGER_KEY_PREFIX):
        self.redis = redis
        self.max_per_user = max_per_user
        self.key_prefix = key_prefix

    def _key(self, user_id: Any) -> str:
        return f"{self.key_prefix}{user_id}"

    async def record(self, user_id: Any, record: Dict[str, Any]) -> None:
        if user_id is None:
            return
        key = self._key(user_id)
        await self.redis.lpush(key, json.dumps(only_allowed_fields(record)))
        await self.redis.ltrim(key, 0, self.max_per_user - 1)

    async def list(self, user_id: Any, limit: int = DEFAULT_MAX_PER_USER) -> List[Dict[str, Any]]:
        if user_id is None:
            return []
        raw = await self.redis.lrange(self._key(user_id), 0, limit - 1)
        out: List[Dict[str, Any]] = []
        for item in raw or []:
            if isinstance(item, (bytes, bytearray)):
                item = item.decode()
            try:
                out.append(json.loads(item))
            except (TypeError, ValueError):
                continue
        return out
