"""Bot admission: the concurrent-bot ceiling a spawn is counted against.

Identity states an account's limits as ``bot_limits`` (bot-limits.v1) on
``/internal/users/{id}/bot-context``; this module reads it and answers one question on every spawn
path: which cap does the seat check (``create_meeting_guarded`` / ``reopen_meeting``) count against?

``bot_limits.admission.mode`` decides:

* ``off``, or ``bot_limits`` absent: the cap the caller already resolved (the gateway's
  ``X-User-Limits``, or the bot-context's ``max_concurrent`` on the calendar path), unchanged.
* ``shadow``: the same cap is enforced; the ceiling this module would enforce is computed and logged
  as ``bot_admission_decision``, so the two can be compared on real traffic before anything changes.
* ``on``: the ceiling replaces the cap. A path that counts no cap (the caller passed None) still
  counts none.

THE CEILING grows with the account's normal use:
``max(own_cap, floor, ceil(peak_factor * peak))``, where ``peak`` is the most bots the account ran at
once over the last ``peak_window_days``. The account's own cap is always part of the maximum, so no
account is ever admitted fewer bots than its cap allows, whatever ``floor`` says. An
own cap of 0 is a blocked account and stays 0: the ceiling never unblocks one.

FAILING CLOSED: a bot-context with no ``bot_limits`` is an identity too old to state them, or one that
could not be reached. With ``VEXA_BOT_LIMITS_REQUIRED`` unset that is today's behaviour (the caller's
cap). Set to ``on``, the spawn is refused with ``AdmissionUnavailable`` (HTTP 503, retry), because
admitting without the limits would admit against no limit at all.
"""
from __future__ import annotations

import math
import os
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.bots.spawn.ports import StartsBusy

MODES = ("off", "shadow", "on")
DEFAULT_PEAK_FACTOR = 1.5
DEFAULT_PEAK_WINDOW_DAYS = 30
#: How long one account's peak is reused before it is read again, per process.
PEAK_TTL_S = 600
#: The most meeting rows one peak read walks; an account past it is read over its newest rows only.
PEAK_ROW_LIMIT = 20000


class AdmissionUnavailable(StartsBusy):
    """The account's limits could not be read and this deployment requires them → HTTP 503, retry."""


@dataclass(frozen=True)
class Decision:
    mode: str
    cap: Optional[int]          # the cap the seat check counts against
    caller_cap: Optional[int]   # the cap the caller resolved before admission
    ceiling: Optional[int] = None
    peak: Optional[int] = None


def limits_required() -> bool:
    return (os.getenv("VEXA_BOT_LIMITS_REQUIRED") or "").strip().lower() in ("on", "true", "1")


def _int(value: Any) -> Optional[int]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value) if value >= 0 and float(value).is_integer() else None


def _positive(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if value > 0 and math.isfinite(value) else None


def read_limits(bot_context: Any) -> Optional[dict]:
    """``bot_limits`` if it is a version-1 object with a readable cap, else None."""
    limits = bot_context.get("bot_limits") if isinstance(bot_context, dict) else None
    if not isinstance(limits, dict) or limits.get("version") != 1:
        return None
    if _int(limits.get("max_concurrent_bots")) is None:
        return None
    return limits


def ceiling(own_cap: int, admission: dict, peak: Optional[int]) -> int:
    """``max(own_cap, floor, ceil(peak_factor * peak))``; an own cap of 0 stays 0."""
    if own_cap <= 0:
        return 0
    floor = _int(admission.get("floor")) or 0
    factor = _positive(admission.get("peak_factor")) or DEFAULT_PEAK_FACTOR
    grown = math.ceil(factor * peak) if peak else 0
    return max(own_cap, floor, grown)


def peak_concurrent(intervals, now: datetime) -> int:
    """The most intervals open at one instant. An interval is ``(start, end)``; an end of None is
    still open (counted to ``now``). An interval that ends as another starts does not overlap it."""
    edges = []
    for start, end in intervals:
        if start is None:
            continue
        end = end or now
        if end <= start:
            continue
        edges.append((start, 1))
        edges.append((end, -1))
    edges.sort(key=lambda e: (e[0], e[1]))
    running = best = 0
    for _, step in edges:
        running += step
        best = max(best, running)
    return best


_peaks: dict = {}


async def _read_peak(session_factory, user_id: int, days: int) -> int:
    from sqlalchemy import select

    from vexa_meeting_api.meeting.tables.models import Meeting

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    since = now - timedelta(days=days)
    stmt = (
        select(Meeting.start_time, Meeting.end_time)
        .where(Meeting.user_id == user_id,
               Meeting.created_at >= since,
               Meeting.start_time.isnot(None),
               Meeting.platform != "browser_session")
        .order_by(Meeting.created_at.desc())
        .limit(PEAK_ROW_LIMIT)
    )
    async with session_factory() as db:
        rows = (await db.execute(stmt)).all()
    return peak_concurrent(((r[0], r[1]) for r in rows), now)


async def account_peak(repo: Any, user_id: int, days: int) -> Optional[int]:
    """The account's peak concurrent bots over ``days``, cached per process for ``PEAK_TTL_S``. None
    when the repository has no database to read (an in-memory test double)."""
    session_factory = getattr(repo, "_session_factory", None)
    if session_factory is None:
        return None
    key = (user_id, days)
    held = _peaks.get(key)
    if held is not None and held[0] > time.monotonic():
        return held[1]
    peak = await _read_peak(session_factory, user_id, days)
    _peaks[key] = (time.monotonic() + PEAK_TTL_S, peak)
    return peak


async def admit(bot_context: Any, caller_cap: Optional[int], *, user_id: int, repo: Any = None) -> Decision:
    """The cap this spawn is counted against. Raises ``AdmissionUnavailable`` only when
    ``VEXA_BOT_LIMITS_REQUIRED`` is on and identity stated no limits."""
    limits = read_limits(bot_context)
    if limits is None:
        if limits_required():
            log_event("bot_admission_unavailable", audience="system", level="warning",
                      span="bots.create", user_id=user_id)
            raise AdmissionUnavailable("bot limits are unavailable; try again shortly")
        return Decision(mode="off", cap=caller_cap, caller_cap=caller_cap)
    admission = limits.get("admission") if isinstance(limits.get("admission"), dict) else {}
    mode = admission.get("mode") if admission.get("mode") in MODES else "off"
    if mode == "off":
        return Decision(mode=mode, cap=caller_cap, caller_cap=caller_cap)
    own_cap = _int(limits["max_concurrent_bots"])
    days = _int(admission.get("peak_window_days")) or DEFAULT_PEAK_WINDOW_DAYS
    peak: Optional[int] = None
    try:
        peak = await account_peak(repo, user_id, days)
    except Exception as e:  # noqa: BLE001 — an unreadable peak leaves own cap and floor, never blocks
        log_event("bot_admission_peak_unreadable", audience="system", level="warning",
                  span="bots.create", user_id=user_id, fields={"reason": type(e).__name__})
    top = ceiling(own_cap, admission, peak)
    enforce = mode == "on" and caller_cap is not None
    decision = Decision(mode=mode, cap=top if enforce else caller_cap, caller_cap=caller_cap,
                        ceiling=top, peak=peak)
    log_event("bot_admission_decision", audience="system", span="bots.create", user_id=user_id,
              fields={"mode": mode, "caller_cap": caller_cap, "own_cap": own_cap, "peak": peak,
                      "peak_window_days": days, "ceiling": top, "enforced_cap": decision.cap})
    return decision
