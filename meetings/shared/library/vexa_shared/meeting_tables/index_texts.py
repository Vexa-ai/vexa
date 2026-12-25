"""The SQL text that an index and the query it serves must share.

The planner uses an expression index only when its text equals the query's character for character. The
table declarations and meeting-api's list query both take the text from here; the live-meeting-set fact of
shared/checks/parity.json holds meeting-api's LIST_PIN_STATUSES, which its in-memory list uses, equal to it.
"""
from __future__ import annotations

#: A meeting in one of these is listed before the rest.
LISTED_FIRST_STATUSES = ("active", "awaiting_admission", "joining", "requested", "scheduled", "stopping")

#: A meeting in one of these has ended; a new meeting on the same link may begin.
TERMINAL_STATUSES = ("completed", "failed")

#: COALESCE(data.scheduled_at, start_time, created_at) as an immutable SQL function. Identity's schema
#: sync creates it; without it the two event-order indexes cannot be created.
MEETING_EVENT_TIME_SQL = "meeting_event_time(data, start_time, created_at)"


def listed_first_sql() -> str:
    """``(status IN (...))`` over ``LISTED_FIRST_STATUSES``: the two indexes that serve the list query's
    ORDER BY."""
    return f"(status IN ({_quoted(LISTED_FIRST_STATUSES)}))"


def not_terminal_sql() -> str:
    """``status NOT IN (...)`` over ``TERMINAL_STATUSES``: the rows the one-live-meeting index covers."""
    return f"status NOT IN ({_quoted(TERMINAL_STATUSES)})"


def _quoted(statuses) -> str:
    return ", ".join(f"'{status}'" for status in statuses)
