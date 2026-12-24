"""Bookings: a planned meeting's bot, booked ahead of its start.

A booking is a planned meeting row: status ``scheduled``, ``data.scheduled_at`` set, auto-join on
(``POST /meetings`` with a time, ``PUT /meetings/{platform}/{native}/intent``, or calendar sync). Booking
N bots for a time window is N planned meetings in that window, one bot per meeting link. Creating them
has no count limit, and a booked bot is admitted exactly like any other bot of its account: the same
cap, from the same bot-context. This module only lets the cluster get ready for bookings, behind
``VEXA_BOT_BOOKING`` (``off`` by default, which makes every function here a no-op):

* MARK. The auto-join sweep stamps each scheduled row with ``data.booking = {"at": <scheduled_at>,
  "seen": <now>}`` the first time it sees that start time. Moving the start time changes ``at``, so
  the row is stamped again. When the sweep starts the row's bot it adds ``spawned``.
* WARM. With ``VEXA_BOT_BOOKING_WARM_AHEAD_S`` set, every replica counts the marked rows that start
  within that many seconds (of accounts not held) and publishes the count as the gauge
  ``vexa_bot_bookings_warm`` on ``/metrics``. The capacity reserve reads it and holds that many more
  placeholder slots, so nodes are up before the bots start.

NO-SHOWS. A booking is a no-show when its bot never reached ``active`` and its owner did not stop it,
or when its start passed by more than the auto-join grace without a bot starting at all. An account
with ``VEXA_BOT_BOOKING_NOSHOW_MAX`` or more no-shows over the last
``VEXA_BOT_BOOKING_NOSHOW_WINDOW_DAYS`` days (default 7) is held: its bookings are not warmed. Nothing
is refused because of it, and the hold ends as old no-shows leave the window. Unset, no account is
held.
"""
from __future__ import annotations

import os
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Optional

from vexa_meeting_api.machinery.infra.logs import log_event

MARK = "booking"
DEFAULT_NOSHOW_WINDOW_DAYS = 7
DEFAULT_GRACE_S = 600
#: How long one account's no-show count is reused before it is read again, per process.
NOSHOW_TTL_S = 600
#: The most booked rows one no-show read walks.
NOSHOW_ROW_LIMIT = 2000
#: Terminal statuses: a bot that ended in one of these without a start time never joined.
_ENDED = ("completed", "failed")


# ── settings ─────────────────────────────────────────────────────────────────────────────────────

def enabled() -> bool:
    return (os.getenv("VEXA_BOT_BOOKING") or "").strip().lower() in ("on", "true", "1")


def _env_int(name: str) -> Optional[int]:
    raw = (os.getenv(name) or "").strip()
    try:
        value = int(raw)
    except ValueError:
        return None
    return value if value > 0 else None


def warm_ahead_s() -> Optional[int]:
    """Seconds ahead the warm count looks; None when warming is off."""
    return _env_int("VEXA_BOT_BOOKING_WARM_AHEAD_S") if enabled() else None


def noshow_max() -> Optional[int]:
    """No-shows at which an account is held; None when no account is held."""
    return _env_int("VEXA_BOT_BOOKING_NOSHOW_MAX")


def noshow_window_days() -> int:
    return _env_int("VEXA_BOT_BOOKING_NOSHOW_WINDOW_DAYS") or DEFAULT_NOSHOW_WINDOW_DAYS


# ── pure helpers ─────────────────────────────────────────────────────────────────────────────────

def parse_iso(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if not isinstance(value, str) or not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _data(row: dict) -> dict:
    data = row.get("data") if isinstance(row, dict) else None
    return data if isinstance(data, dict) else {}


def mark_of(data: Any) -> Optional[dict]:
    mark = data.get(MARK) if isinstance(data, dict) else None
    return mark if isinstance(mark, dict) else None


def mark_patch(row: dict, now: datetime) -> Optional[dict]:
    """The ``data`` patch that marks ``row``, or None when its current start time is already marked
    (or it has none)."""
    data = _data(row)
    at = data.get("scheduled_at")
    start = parse_iso(at)
    if data.get("auto_join") is False or data.get("stop_requested"):
        return None
    if start is None or start <= now:
        return None
    mark = mark_of(data)
    if mark is not None and mark.get("at") == at:
        return None
    return {MARK: {"at": at, "seen": now.isoformat()}}


def lead_s(data: Any) -> Optional[float]:
    """Seconds between when the row's current start time was first seen and that start; None when the
    row carries no mark for its current start time."""
    mark = mark_of(data)
    if mark is None or mark.get("at") != (data or {}).get("scheduled_at"):
        return None
    at, seen = parse_iso(mark.get("at")), parse_iso(mark.get("seen"))
    if at is None or seen is None:
        return None
    return (at - seen).total_seconds()


def is_no_show(row: dict, now: datetime, grace_s: float = DEFAULT_GRACE_S) -> bool:
    """A booked row whose bot never joined and whose owner did not stop it."""
    data = _data(row)
    mark = mark_of(data)
    if mark is None:
        return False
    if data.get("auto_join") is False or data.get("stop_requested") or data.get("completion_reason") == "stopped":
        return False
    if data.get("scheduled_at") != mark.get("at"):
        return False
    status = row.get("status")
    if status == "scheduled":
        at = parse_iso(mark.get("at"))
        return at is not None and now > at + timedelta(seconds=grace_s)
    if status in _ENDED:
        return bool(mark.get("spawned")) and not row.get("start_time")
    return False


def warm_count(rows: Iterable[dict], now: datetime, ahead_s: float,
               held: Iterable[Any] = ()) -> int:
    """Marked scheduled rows that start in ``(now, now + ahead_s]`` and will be joined, of accounts not
    in ``held``."""
    held = set(held)
    count = 0
    for row in rows:
        data = _data(row)
        if row.get("status") != "scheduled" or row.get("user_id") in held:
            continue
        if data.get("stop_requested") or data.get("auto_join") is False:
            continue
        if not row.get("native_meeting_id") or row.get("platform") in (None, "", "unknown"):
            continue
        if lead_s(data) is None:
            continue
        at = parse_iso(data.get("scheduled_at"))
        if at is not None and now < at <= now + timedelta(seconds=ahead_s):
            count += 1
    return count


# ── no-shows ─────────────────────────────────────────────────────────────────────────────────────

_noshows: dict = {}


async def _read_noshows(session_factory, user_id: int, days: int, grace_s: float) -> int:
    from sqlalchemy import select

    from vexa_meeting_api.meeting.tables.models import Meeting

    now = datetime.now(timezone.utc)
    since = now.replace(tzinfo=None) - timedelta(days=days)
    stmt = (
        select(Meeting.status, Meeting.start_time, Meeting.data[MARK],
               Meeting.data["stop_requested"], Meeting.data["completion_reason"],
               Meeting.data["auto_join"], Meeting.data["scheduled_at"])
        .where(Meeting.user_id == user_id,
               Meeting.created_at >= since,
               Meeting.data.has_key(MARK))
        .order_by(Meeting.created_at.desc())
        .limit(NOSHOW_ROW_LIMIT)
    )
    async with session_factory() as db:
        rows = (await db.execute(stmt)).all()
    return sum(1 for status, start, mark, stopped, reason, auto_join, scheduled_at in rows if is_no_show(
        {"status": status, "start_time": start,
         "data": {MARK: mark, "stop_requested": stopped, "completion_reason": reason,
                  "auto_join": auto_join, "scheduled_at": scheduled_at}},
        now, grace_s))


async def account_noshows(repo: Any, user_id: int, days: int,
                          grace_s: float = DEFAULT_GRACE_S) -> Optional[int]:
    """The account's no-shows over ``days``, cached per process for ``NOSHOW_TTL_S``. None when the
    repository has no database to read (an in-memory test double)."""
    session_factory = getattr(repo, "_session_factory", None)
    if session_factory is None:
        return None
    key = (user_id, days)
    held = _noshows.get(key)
    if held is not None and held[0] > time.monotonic():
        return held[1]
    count = await _read_noshows(session_factory, user_id, days, grace_s)
    _noshows[key] = (time.monotonic() + NOSHOW_TTL_S, count)
    return count


async def is_held(repo: Any, user_id: int) -> bool:
    """Whether the account is held for no-shows. False when no threshold is set, and when the count
    cannot be read (a hold is never placed on a guess)."""
    top = noshow_max()
    if top is None:
        return False
    try:
        count = await account_noshows(repo, user_id, noshow_window_days())
    except Exception as e:  # noqa: BLE001 — an unreadable count places no hold
        log_event("bot_booking_noshows_unreadable", audience="system", level="warning",
                  span="bots.create", user_id=user_id, fields={"reason": type(e).__name__})
        return False
    return count is not None and count >= top


# ── the sweep's hooks ────────────────────────────────────────────────────────────────────────────

async def mark_rows(repo: Any, rows: Iterable[dict], now: datetime) -> int:
    """Mark eligible future starts once. Returns how many."""
    if not enabled():
        return 0
    marked = 0
    for row in rows:
        if row.get("status") not in (None, "scheduled"):
            continue
        patch = mark_patch(row, now)
        if patch is None:
            continue
        await repo.merge_meeting_data(row["id"], patch, quiet=True)
        row.setdefault("data", {})
        if isinstance(row["data"], dict):
            row["data"].update(patch)
        marked += 1
    return marked


def spawned_patch(row: dict, now: datetime) -> Optional[dict]:
    """The patch that records a booked bot's start on its mark, or None for an unmarked row."""
    if not enabled():
        return None
    mark = mark_of(_data(row))
    if mark is None:
        return None
    return {MARK: {**mark, "spawned": now.isoformat()}}


async def warm_tick(repo: Any, now: Optional[datetime] = None) -> Optional[int]:
    """Count the booked bots starting within the warm-up window and publish the count. None (and no
    gauge) when warming is off."""
    ahead = warm_ahead_s()
    if ahead is None:
        return None
    now = now or datetime.now(timezone.utc)
    rows = await repo.list_scheduled_meetings()
    horizon = now + timedelta(seconds=ahead)
    users = set()
    for row in rows:
        at = parse_iso(_data(row).get("scheduled_at"))
        if at is not None and now < at <= horizon:
            users.add(row.get("user_id"))
    held = [u for u in users if u is not None and await is_held(repo, u)]
    count = warm_count(rows, now, ahead, held)
    from vexa_meeting_api.machinery.infra import metrics
    metrics.BOOKINGS_WARM.set(count)
    return count
