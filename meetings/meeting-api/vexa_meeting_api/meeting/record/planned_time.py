"""The time of a planned meeting on its row, and whose it is: the person's, or its calendar event's."""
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
