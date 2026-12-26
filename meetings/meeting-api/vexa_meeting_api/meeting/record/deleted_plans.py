"""Which dates of a calendar's events the person deleted the plan of.

Calendar sync plans every event of a feed it finds no row for, so a deleted plan would be planned again at the next
pass, and its bot sent. A date the person deleted is noted in Redis, one key per connection and event, until it is over
or the account is erased. The key holds a digest of the event's UID and the value the date: nothing of what the event
says."""
from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone
from typing import Iterable, Optional

from vexa_meeting_api.machinery.infra.instants import parse_instant

#: How long after its date a note stays: well past the time a sync still plans a meeting that has begun.
KEPT_AFTER = timedelta(hours=1)


def key(user_id: int, calendar_id: Optional[str], uid: str) -> str:
    return f"{prefix(user_id)}{calendar_id or ''}:{hashlib.sha256(uid.encode()).hexdigest()}"


def prefix(user_id: int) -> str:
    return f"cal:deleted:{user_id}:"


def notes(user_id: int, data: dict, *, now: Optional[datetime] = None) -> list[tuple[str, str, int]]:
    """``(key, date, seconds to keep it)`` for each connection the deleted plan came from; none for a plan made by
    hand and for a date that is over. The date is the event's own, also when the person had set another."""
    at = data.get("calendar_scheduled_at") or data.get("scheduled_at")
    when = parse_instant(at) if isinstance(at, str) else None
    left = int((when + KEPT_AFTER - (now or datetime.now(timezone.utc))).total_seconds()) if when else 0
    if left <= 0:
        return []
    sources = [s for s in data.get("calendar_sources") or [] if isinstance(s, dict) and s.get("id") and s.get("uid")]
    events = [(s["id"], s["uid"]) for s in sources] or [(None, uid) for uid in [data.get("calendar_uid")] if uid]
    return [(key(user_id, calendar_id, str(uid)), at, left) for calendar_id, uid in events]


async def note(redis, user_id: int, data: dict) -> None:
    for name, at, left in notes(user_id, data):
        await redis.set(name, at, ex=left)


async def noted(redis, user_id: int, calendar_id: Optional[str], uids: Iterable[str]) -> dict[str, str]:
    """``{uid: date}`` of the events of one connection (``None``: the feed from before there were several)."""
    uids = list(uids)
    if redis is None or not uids:
        return {}
    found = await redis.mget([key(user_id, calendar_id, uid) for uid in uids])
    return {uid: at.decode() if isinstance(at, bytes) else at for uid, at in zip(uids, found) if at}


async def forget(redis, user_id: int) -> None:
    """Remove every note of one person."""
    names = [name async for name in redis.scan_iter(match=f"{prefix(user_id)}*", count=1000)]
    if names:
        await redis.delete(*names)
