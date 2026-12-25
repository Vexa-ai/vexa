"""Whose occurrence a start serves when it claims a planned row.

A start for a room the person has a plan for runs on the plan's row (``create_meeting_guarded``,
``create_meeting_queued``). A bot sent by hand to a recurring link can so take the row of an occurrence
days away; if the row kept that ``scheduled_at``, calendar sync would read the ended run as that
occurrence, already served, and no bot would come to it.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Optional


def _parse_utc(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def claim_window(waiting_room_ms: Any, default_ms: int) -> dict:
    """The claim arguments of a start made now, by a bot that waits ``waiting_room_ms`` for admission."""
    if isinstance(waiting_room_ms, bool) or not isinstance(waiting_room_ms, int) or waiting_room_ms <= 0:
        waiting_room_ms = default_ms
    now = datetime.now(timezone.utc)
    return {"claimed_at": now.isoformat(),
            "preserve_planned_schedule_until": (now + timedelta(milliseconds=waiting_room_ms)).isoformat()}


def claimed_plan_data(planned: dict, spawn_data: dict, *, claimed_at: Optional[str],
                      preserve_schedule_until: Optional[str]) -> dict:
    """``spawn_data`` over ``planned``, with ``scheduled_at`` moved to ``claimed_at`` when the plan is a
    calendar's occurrence later than the bot could still be waiting for.

    Only a calendar brings the occurrence back as a row of its own, so a plan made by hand keeps its
    time. So does an occurrence with auto-join off: the row brought back would follow the calendar's
    policy, and send a bot the person had said no to.
    """
    result = {**planned, **spawn_data}
    if not planned.get("calendar_uid") or planned.get("auto_join") is False:
        return result
    scheduled_at, until = _parse_utc(planned.get("scheduled_at")), _parse_utc(preserve_schedule_until)
    if claimed_at and scheduled_at is not None and until is not None and scheduled_at > until:
        result["scheduled_at"] = claimed_at
        result.pop("calendar_scheduled_at", None)
    return result
