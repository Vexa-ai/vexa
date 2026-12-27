"""A bot still stands in the waiting room: its owner is told a second time.

The first `bot.waiting_for_admission` goes out as the bot gets there (`callbacks.announce`). Google Meet ends an
unanswered request after about ten minutes, so one more while somebody can still press Admit is worth sending.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from vexa_meeting_api.bots.lifecycle.callbacks.announce import meeting_projection
from vexa_meeting_api.bots.lifecycle.status import BotStatus
from vexa_meeting_api.bots.lifecycle.status_webhook import build_still_waiting_envelope
from vexa_meeting_api.events.webhooks import deliver_to_customer

SPAN = "lifecycle.still_waiting"
WAITING = BotStatus.AWAITING_ADMISSION.value
#: On the row: when the wait began of which the owner was told a second time.
TOLD_AGAIN = "waiting_told_again"


async def tell_again(repo: Any, sink: Any, ledger: Any, *, after_s: float, now: Optional[datetime] = None) -> int:
    """One pass: every wait older than `after_s` is told once more. Returns how many were."""
    now = now or datetime.now(timezone.utc)
    told = 0
    for waiting in await repo.list_waiting_for_admission():
        since = waiting_since(waiting["trail"])
        if since is None or waiting["told_again"] == since or _age_s(since, now) < after_s:
            continue
        # Marked first: a pass that breaks off loses one notice and never repeats one.
        if not await repo.merge_meeting_data(waiting["id"], {TOLD_AGAIN: since}, quiet=True):
            continue
        row = await repo.get_meeting(waiting["id"])
        if not _waits_on(row, since):
            continue    # let in, stopped or ended meanwhile
        envelope = build_still_waiting_envelope(meeting_projection(row), since, row["data"])
        await deliver_to_customer(sink, ledger, row, (envelope,), span=SPAN)
        told += 1
    return told


def waiting_since(trail: Any) -> Optional[str]:
    """When the wait that goes on now began: the last move of the trail, when it led into the waiting room."""
    last = trail[-1] if isinstance(trail, list) and trail else None
    since = last.get("timestamp") if isinstance(last, dict) and last.get("to") == WAITING else None
    return since if isinstance(since, str) else None


def _waits_on(row: Optional[dict], since: str) -> bool:
    if row is None or row.get("status") != WAITING:
        return False
    data = row.get("data") or {}
    return not data.get("stop_requested") and waiting_since(data.get("status_transition")) == since


def _age_s(since: str, now: datetime) -> float:
    """Seconds since then; a time that cannot be read is no age, so nothing is told."""
    try:
        start = datetime.fromisoformat(since.replace("Z", "+00:00"))
        return (now - start).total_seconds()
    except (ValueError, TypeError):
        return 0.0
