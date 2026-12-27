"""What of a planned meeting's row is the person's and what its calendar event's: its time, and whether a bot joins."""
from __future__ import annotations

from typing import Optional


def set_time(data: dict, at: Optional[str], *, by_user: bool) -> None:
    """Write a plan's time, ``None`` clears it. When the person sets the time of a meeting from a calendar, the
    event's own stays beside it as ``calendar_scheduled_at``: calendar sync keeps the person's time until the
    event has another one. Every other write ends that."""
    if not (by_user and data.get("calendar_uid")):
        data.pop("calendar_scheduled_at", None)
    elif data.get("scheduled_at"):
        data.setdefault("calendar_scheduled_at", data["scheduled_at"])
    if at:
        data["scheduled_at"] = at
    else:
        data.pop("scheduled_at", None)


def keeps_the_users_choice(data: dict, updates: dict) -> bool:
    """Does the row keep its ``auto_join`` against this patch? Calendar sync sends the calendars' own setting along
    with ``calendar_sources``, from a row it read before it fetched the feeds. When the person has chosen for this
    meeting since then (``auto_join_user_set`` on the row as it is now), their choice stays."""
    return "calendar_sources" in updates and "auto_join_user_set" not in updates and bool(data.get("auto_join_user_set"))
