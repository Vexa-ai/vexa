"""Debt: minutes a bot ran through while the authority could not be reached. They are booked on the
meeting's row and asked about later, also after the meeting has ended."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from vexa_meeting_api.bots.authority.contract import BOUNDARY
from vexa_meeting_api.bots.authority.wire_time import parse_time


def debt_by_boundary(admission: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The booked minutes by their boundary; an entry without one is left out."""
    entries = admission.get("debt_boundaries")
    if not isinstance(entries, list):
        return {}
    return {
        item["boundary"]: item
        for item in entries
        if isinstance(item, dict) and isinstance(item.get("boundary"), str)
    }


def concurrency_when_served(entry: dict[str, Any] | None) -> int | None:
    """The person's bots at the time a booked minute was served, when the entry holds it."""
    stored = entry.get("active_concurrency") if entry else None
    if isinstance(stored, int) and not isinstance(stored, bool) and stored >= 0:
        return stored
    return None


def due_minutes(
    debt: dict[str, dict[str, Any]], last_boundary: datetime, until: datetime, *, live: bool
) -> list[datetime]:
    """The minutes to ask about now, in order. A running session owes every minute after
    ``last_boundary``; its debt is among them, since booking debt never moves the boundary. One that no
    longer runs owes only what it booked. Raises ValueError for a booked boundary that is no time."""
    if not live:
        return sorted(parse_time(key, "debt boundary") for key in debt)
    due = []
    boundary = last_boundary + BOUNDARY
    while boundary <= until:
        due.append(boundary)
        boundary += BOUNDARY
    return due
