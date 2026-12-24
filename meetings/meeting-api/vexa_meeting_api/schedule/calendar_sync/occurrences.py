"""When a calendar event happens next, and whether two times name the same occurrence."""
from __future__ import annotations

import re
from datetime import date, datetime, time, timezone
from itertools import takewhile
from typing import Any, Optional

from vexa_meeting_api.schedule.calendar_sync.changeover import TwoReadings

# How far ahead the importer looks (events beyond it import on a later sweep) and how far back a
# started occurrence still counts as "next" (keeps a due row alive while the auto-join grace runs).
DEFAULT_HORIZON_DAYS = 14

DEFAULT_LOOKBACK_S = 900

# How close two ``scheduled_at`` values must be to be the SAME occurrence of a UID. A feed nudging
# a start by a few seconds between sweeps is the same occurrence; the next occurrence of any real
# recurrence is minutes-to-days away, never inside this. Deliberately far below the shortest
# plausible recurrence interval — the suppression this scopes must NEVER reach tomorrow's meeting.
OCCURRENCE_MATCH_S = 300


_UNTIL_DATE = re.compile(r"(?<=UNTIL=)\d{8}(?=;|$)", re.IGNORECASE)


class UnreadableRule(ValueError):
    """A repeating event whose rule cannot be read: when it happens is unknown, not never."""


def _through_its_last_day(rule: str, seed: datetime) -> str:
    """The rule with an ``UNTIL`` that is a plain date read as the end of that day in the event's timezone. The
    expansion takes only a time in UTC there."""
    def end_of_day(found) -> str:
        last = datetime.combine(datetime.strptime(found[0], "%Y%m%d"), time(23, 59, 59), tzinfo=seed.tzinfo)
        return last.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return _UNTIL_DATE.sub(end_of_day, rule)


def as_utc(value: Any) -> Optional[datetime]:
    """An icalendar DTSTART (datetime or all-day date) → tz-aware UTC datetime."""
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, date):
        return datetime.combine(value, time(0, 0), tzinfo=timezone.utc)
    return None


def next_occurrence(comp, *, window_start: datetime, window_end: datetime, skip: Optional[set] = None,
                     changeover: Optional[tuple] = None) -> tuple[Optional[datetime], Optional[datetime]]:
    """The event's next occurrence inside the window — DTSTART for a one-off, RRULE-expanded
    (EXDATE-respecting) for a recurring event. ``None`` when nothing falls in the window.
    ``skip`` = occurrence datetimes claimed by RECURRENCE-ID override components — those
    instances belong to the overrides, never to the master's expansion.

    ``UnreadableRule`` when the event repeats by a rule that cannot be read.

    With it the other time the occurrence may have been planned at, while a deployment changes over
    (``TwoReadings``)."""
    raw_dtstart = comp.get("DTSTART") and comp.get("DTSTART").dt
    dtstart = as_utc(raw_dtstart)
    if dtstart is None:
        return None, None
    rrule_prop = comp.get("RRULE")
    if not rrule_prop:
        return (dtstart if window_start <= dtstart <= window_end else None), None

    from dateutil.rrule import rrulestr

    # Expand in the event's OWN timezone, never in UTC. A recurrence is a WALL-CLOCK rule
    # ("every Wednesday at 15:00 in Madrid"), so stepping a UTC-normalised DTSTART pins every
    # instance to the offset the series happened to start with: a rule created in winter fires
    # an hour late all summer, and one created in summer fires an hour early all winter. The
    # seed keeps its tzinfo and each occurrence is converted below, where the offset is
    # recomputed per instance. This also keeps EXDATE comparable: exclusions carry their own
    # correct offset, so a mismatched expansion silently resurrects cancelled instances.
    seed = raw_dtstart if isinstance(raw_dtstart, datetime) and raw_dtstart.tzinfo else dtstart
    try:
        rule_text = _through_its_last_day(rrule_prop.to_ical().decode(), seed)
        rule = rrulestr(rule_text, dtstart=seed)
    except (ValueError, TypeError, AttributeError, OverflowError) as e:
        raise UnreadableRule(type(e).__name__) from None
    exdates: set[datetime] = set(skip or ())
    ex_prop = comp.get("EXDATE")
    for ex in (ex_prop if isinstance(ex_prop, list) else [ex_prop] if ex_prop else []):
        for d in getattr(ex, "dts", []):
            ex_utc = as_utc(d.dt)
            if ex_utc:
                exdates.add(ex_utc)
    if changeover:
        dates = TwoReadings(rule_text, seed).dates(window_start, window_end, changeover)
    else:
        own = map(as_utc, rule.xafter(window_start, inc=True))
        dates = ((at, None) for at in takewhile(lambda at: at <= window_end, own))
    return next((call for call in dates if call[0] not in exdates), (None, None))


def parse_iso(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def same_occurrence(left: Any, right: Any) -> bool:
    """Do two ISO ``scheduled_at`` values name the same occurrence (within OCCURRENCE_MATCH_S)?"""
    a, b = as_utc(parse_iso(left)), as_utc(parse_iso(right))
    if a is None or b is None:
        return False
    return abs((a - b).total_seconds()) <= OCCURRENCE_MATCH_S


def is_of(row: dict, ev: dict) -> bool:
    """Is the row's date the event's occurrence? While a deployment changes over, at either of the
    occurrence's times (``also_at``). A row the user gave another time is still of its event's occurrence
    (``calendar_scheduled_at``)."""
    data = row.get("data") if isinstance(row.get("data"), dict) else {}
    return any(same_occurrence(data.get(planned), ev.get(key))
               for planned in ("scheduled_at", "calendar_scheduled_at") for key in ("scheduled_at", "also_at"))
