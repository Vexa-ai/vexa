"""How long a quiet meeting row is left alone before a sweep looks at it, and how long a stopping bot is
given. The one definition both sides of `ports/sweep_listings.py` read.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from vexa_meeting_api.meeting.tables.statuses import PRE_ACTIVE_STATUSES

#: ``data`` key: when the user's stop was recorded, beside ``stop_requested``.
STOP_REQUESTED_AT = "stop_requested_at"
#: The service authority's reason code, on a call that its denial stopped. Written once, with the stop.
STOPPED_BY_AUTHORITY = "stopped_by_authority"

#: ``data`` key: when the stopping bot last wrote to its row itself (a recording chunk).
BOT_WROTE_AT = "bot_wrote_at"

#: However long a stopping bot keeps writing, its row is reconciled this many seconds after the stop
#: (``STOP_RECONCILE_MAX_S`` sets another number). The default is the longest a healthy stop takes by
#: the bot's own bounds: 25 s for the last transcription (STOP_TRANSCRIBE_BUDGET_MS) + 8 s to leave
#: the room + 91.5 s for one recording chunk (three tries of 30 s and their backoff). A longer STOP_RECONCILE_GRACE_S wins.
DEFAULT_STOP_MAX_S = 125.0


def stop_max_s() -> float:
    try:
        value = float(os.getenv("STOP_RECONCILE_MAX_S") or DEFAULT_STOP_MAX_S)
    except ValueError:
        return DEFAULT_STOP_MAX_S
    return value if value > 0 else DEFAULT_STOP_MAX_S


def _instant(value: Any) -> Optional[datetime]:
    try:
        at = value if isinstance(value, datetime) else datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def is_leaving(status: Optional[str], stop_requested: Any) -> bool:
    """A bot asked to leave, whose row is held to the short stop window. A stop of a bot that waits for
    help keeps ``needs_help``, so that the row still says it never got in."""
    return status == "stopping" or (status == "needs_help" and bool(stop_requested))


def quiet_since(status: Optional[str], updated_at: Any, data: Any, grace: float) -> Optional[datetime]:
    """When a row's ``grace`` started. A leaving row's (``is_leaving``) is its stop, or its bot's own last write after
    it, so that the row is due at most ``stop_max_s()`` after the stop. A stop recorded before the time was
    kept has only ``updated_at``, as has every other status."""
    data = data if isinstance(data, dict) else {}
    leaving = is_leaving(status, data.get("stop_requested"))
    stopped = _instant(data.get(STOP_REQUESTED_AT)) if leaving else None
    if stopped is None:
        return _instant(updated_at)
    wrote = _instant(data.get(BOT_WROTE_AT))
    if wrote is None or wrote <= stopped:
        return stopped
    return min(wrote, stopped + timedelta(seconds=max(0.0, stop_max_s() - grace)))


def reconcile_grace_for_status(
    status: Optional[str],
    stop_grace: float,
    active_grace: float,
    preactive_grace: Optional[float] = None,
    *,
    stop_requested: Any = False,
) -> float:
    """The reconcile window a stale row is measured against — the ONE definition both the SQL adapter
    and the in-memory fake read, so the two listings can never drift.

      * LEAVING        → ``stop_grace``      (``is_leaving``: a stop was requested, clear it fast)
      * PRE-ACTIVE     → ``preactive_grace`` (must OUTLAST the lobby budget we issued — #862)
      * everything else→ ``active_grace``    (a bot-present row: a longer idle before we look)
    """
    if is_leaving(status, stop_requested):
        return stop_grace
    # Their row goes quiet by DESIGN: a bot parked in a waiting room reports `awaiting_admission` once and
    # then polls silently for its whole lobby budget, so they carry their OWN (longer) window.
    if status in PRE_ACTIVE_STATUSES:
        return active_grace if preactive_grace is None else preactive_grace
    return active_grace
