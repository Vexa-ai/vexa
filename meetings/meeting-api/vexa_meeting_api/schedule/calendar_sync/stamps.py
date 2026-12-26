"""How a person's last calendar sync went, kept in Redis at ``cal:sync:{user_id}``."""
from __future__ import annotations

import json
from typing import Any, Optional


def aggregate_stamps(stamps: list[dict]) -> dict:
    """Preserve the legacy per-user status while plural feeds keep per-connection stamps."""
    counts = {"created": 0, "updated": 0, "cancelled": 0}
    for stamp in stamps:
        for key in counts:
            counts[key] += int((stamp.get("counts") or {}).get(key, 0))
    return {
        "last_sync": stamps[-1]["last_sync"],
        "last_error": next(
            (stamp["last_error"] for stamp in stamps if stamp.get("last_error")), None
        ),
        "counts": counts,
        "calendars": stamps,
    }


async def store_stamp(redis_client: Any, user_id: int, stamp: dict,
                      calendar_id: Optional[str] = None) -> None:
    """Best-effort persist of the stamp to ``cal:sync:{user_id}`` (the panel's status read)."""
    try:
        await redis_client.set(_key(user_id, calendar_id), json.dumps(stamp))
    except Exception:
        pass


async def read_stamp(redis_client: Any, user_id: int,
                     calendar_id: Optional[str] = None) -> Optional[dict]:
    """The last stamp for a user, or ``None`` when no sync has run yet."""
    try:
        raw = await redis_client.get(_key(user_id, calendar_id))
    except Exception:
        return None
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def _key(user_id: int, calendar_id: Optional[str]) -> str:
    """The Redis key of a stamp: one per connection, or the person's aggregate when no calendar is named."""
    return f"cal:sync:{user_id}:{calendar_id}" if calendar_id else f"cal:sync:{user_id}"
