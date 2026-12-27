"""When a calendar event happens next, and whether two times name the same occurrence."""
from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta, timezone
from itertools import takewhile
from typing import Any, Optional

from vexa_meeting_api.schedule.calendar_sync.changeover import TwoReadings
from vexa_meeting_api.schedule.calendar_sync.rule_walk import RuleWalks, UnreadableRule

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

# The rules whose dates repeat every fixed length of wall-clock time, by that length for INTERVAL=1.
_FIXED_STEP = {"SECONDLY": timedelta(seconds=1), "MINUTELY": timedelta(minutes=1), "HOURLY": timedelta(hours=1),
               "DAILY": timedelta(days=1), "WEEKLY": timedelta(weeks=1)}
_FREQ = re.compile(r"(?:^|;)FREQ=(\w+)", re.IGNORECASE)
_INTERVAL = re.compile(r"(?:^|;)INTERVAL=(\d+)", re.IGNORECASE)
_COUNT = re.compile(r"(?:^|;)COUNT=", re.IGNORECASE)

# How far before the window a walk that starts near it begins: more than a clock change and a day, so a date
# whose wall-clock time is a little before the window's but whose UTC time is inside it is still walked.
_LEAD = timedelta(days=2)


def _through_its_last_day(rule: str, seed: datetime) -> str:
    """The rule with an ``UNTIL`` that is a plain date read as the end of that day in the event's timezone. The
    expansion takes only a time in UTC there."""
    def end_of_day(found) -> str:
        last = datetime.combine(datetime.strptime(found[0], "%Y%m%d"), time(23, 59, 59), tzinfo=seed.tzinfo)
        return last.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return _UNTIL_DATE.sub(end_of_day, rule)


def _seed_near(rule: str, seed: datetime, window_start: datetime) -> datetime:
    """A start for the walk close before ``window_start`` that gives the same dates from there on as ``seed``.

    It is ``seed`` moved by whole steps of the rule (``INTERVAL`` times its length), so its time of day, its weekday
    and the phase of the interval stay those of ``seed``, and every part of the rule that ``seed`` fills in is filled
    in the same. The walk counts steps in wall-clock time, so the move does too. A rule with ``COUNT`` counts from
    its first date, and a monthly or yearly one has no fixed step: for those, and when the window is not past
    ``seed``, ``seed`` itself."""
    freq = _FREQ.search(rule)
    step = _FIXED_STEP.get(freq[1].upper()) if freq else None
    if step is None or _COUNT.search(rule):
        return seed
    interval = _INTERVAL.search(rule)
    step *= int(interval[1]) if interval else 1
    if not step:
        return seed
    wall_clock = seed.replace(tzinfo=None)
    steps = (window_start.astimezone(seed.tzinfo).replace(tzinfo=None) - _LEAD - wall_clock) // step
    return (wall_clock + steps * step).replace(tzinfo=seed.tzinfo) if steps > 0 else seed


def as_utc(value: Any) -> Optional[datetime]:
    """An icalendar DTSTART (datetime or all-day date) → tz-aware UTC datetime."""
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, date):
        return datetime.combine(value, time(0, 0), tzinfo=timezone.utc)
    return None


def next_occurrence(comp, *, window_start: datetime, window_end: datetime, skip: Optional[set] = None,
                     changeover: Optional[tuple] = None,
                     walks: Optional[RuleWalks] = None) -> tuple[Optional[datetime], Optional[datetime]]:
    """The event's next occurrence inside the window — DTSTART for a one-off, RRULE-expanded
    (EXDATE-respecting) for a recurring event. ``None`` when nothing falls in the window.
    ``skip`` = occurrence datetimes claimed by RECURRENCE-ID override components — those
    instances belong to the overrides, never to the master's expansion.

    ``UnreadableRule`` when the event repeats by a rule that cannot be read, or not within the bounds of
    ``rule_walk``. ``walks``: those of the feed's other events, which share a bound with this one.

    With it the other time the occurrence may have been planned at, while a deployment changes over
    (``TwoReadings``)."""
    raw_dtstart = comp.get("DTSTART") and comp.get("DTSTART").dt
    dtstart = as_utc(raw_dtstart)
    if dtstart is None:
        return None, None
    rrule_prop = comp.get("RRULE")
    if not rrule_prop:
        return (dtstart if window_start <= dtstart <= window_end else None), None

    # Expand in the event's OWN timezone, never in UTC. A recurrence is a WALL-CLOCK rule
    # ("every Wednesday at 15:00 in Madrid"), so stepping a UTC-normalised DTSTART pins every
    # instance to the offset the series happened to start with: a rule created in winter fires
    # an hour late all summer, and one created in summer fires an hour early all winter. The
    # seed keeps its tzinfo and each occurrence is converted below, where the offset is
    # recomputed per instance. This also keeps EXDATE comparable: exclusions carry their own
    # correct offset, so a mismatched expansion silently resurrects cancelled instances.
    seed = raw_dtstart if isinstance(raw_dtstart, datetime) and raw_dtstart.tzinfo else dtstart
    exdates: set[datetime] = set(skip or ())
    ex_prop = comp.get("EXDATE")
    for ex in (ex_prop if isinstance(ex_prop, list) else [ex_prop] if ex_prop else []):
        for d in getattr(ex, "dts", []):
            ex_utc = as_utc(d.dt)
            if ex_utc:
                exdates.add(ex_utc)
    walks = walks or RuleWalks()
    with walks.of_one_event():
        rule_text = _through_its_last_day(rrule_prop.to_ical().decode(), seed)
        if changeover:
            dates = TwoReadings(rule_text, seed, walks).dates(window_start, window_end, changeover)
        else:
            rule = walks.rule(rule_text, _seed_near(rule_text, seed, window_start))
            own = map(as_utc, walks.dates(rule, window_start))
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
