"""One pass over finished meetings: those past their age are erased, and deletions that waited for a hold are
finished once it is lifted.

Each meeting goes through the erase ``DELETE /meetings/{id}`` runs, which asks the hold again beside every
deletion. A meeting that became a plan since it was listed stays. A second pass finds nothing left to do.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Awaitable, Callable, Optional

from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.meeting.retention import policy
from vexa_meeting_api.meeting.retention.hold import HoldRefusal

#: Rows read at once, and meetings erased in one pass. ``sweep_all`` goes on with the next pass at once, which reads
#: the ages again, so that taking a wrong age away stops a long sweep.
BATCH = 200
MOST_IN_A_PASS = 1000

#: ``MeetingDeletion.delete``.
Erase = Callable[..., Awaitable[dict]]


async def sweep_expired(store, erase: Erase, *, default_days: Optional[int], now: Optional[datetime] = None) -> dict:
    """Run one pass and return ``{erased, held, failed}``. ``held`` are past their age and kept by a hold."""
    now = now or datetime.now(timezone.utc)
    counts = {"erased": 0, "held": 0, "failed": 0}
    for row in await store.waiting_for_hold():
        await _erase(store, erase, row, counts, reason="asked_before_hold")
    ages = await store.ages()
    last = 0
    while counts["erased"] < MOST_IN_A_PASS:
        rows = await store.maybe_past(now, ages, default_days, after_id=last, limit=BATCH)
        if not rows:
            break
        last = rows[-1]["id"]
        for row in rows:
            days = policy.days_for(row["user_id"], row["workspace_id"], ages, default_days)
            if not policy.is_past(row["ended"], days, now):
                continue
            if row["held"]:
                counts["held"] += 1
            else:
                await _erase(store, erase, row, counts, reason="age")
    if any(counts.values()):
        log_event("retention_swept", audience="operator", span="meetings.retention", fields=dict(counts))
    return counts


async def sweep_all(store, erase: Erase, *, default_days: Optional[int]) -> None:
    """Passes, one after the other, until one ends before it is full."""
    while (await sweep_expired(store, erase, default_days=default_days))["erased"] >= MOST_IN_A_PASS:
        pass


async def _erase(store, erase: Erase, row: dict, counts: dict, *, reason: str) -> None:
    """Erase one meeting and read it back. One that fails is logged and tried again by the next pass."""
    try:
        await erase(row["user_id"], row["id"], may_defer=False, account=True, plans=False)
        if not await store.is_erased(row["id"]):
            raise RuntimeError("the meeting was not empty when read back")
    except HoldRefusal:
        counts["held"] += 1
    except Exception as e:  # noqa: BLE001 — one meeting that cannot be erased must not keep the rest
        counts["failed"] += 1
        log_event("retention_erase_failed", audience="operator", level="warning", span="meetings.retention",
                  user_id=row["user_id"], meeting_id=str(row["id"]), fields={"error_type": type(e).__name__})
    else:
        counts["erased"] += 1
        log_event("meeting_erased_by_retention", audience="user", span="meetings.retention",
                  user_id=row["user_id"], meeting_id=str(row["id"]), fields={"reason": reason})
