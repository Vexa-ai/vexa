"""calendar_sync.changeover — a deployment moves from stepping a series in UTC to the event's own timezone.

A repeating event keeps its wall-clock time: every Wednesday at 15:00 in Madrid. Stepped in UTC, the same
rule gives other times: an hour off once the clocks have changed and, where the rule names days, a day off
near midnight (Monday 00:30 in Madrid is Sunday in UTC). A deployment that planned its meetings that way
moves to the events' own times with two settings:

- ``VEXA_CALENDAR_LOCAL_TIME_FROM``: the dates before it keep the time stepping gives them, the dates from it
  on have their own;
- ``VEXA_CALENDAR_LOCAL_TIME_UNTIL``: the way back. The dates from it on are stepped in UTC again.

The date decides, never the clock. The two readings put one call at two times, and the earlier of them says
which reading the call belongs to. So a call is planned at one of its times, the same one at every sync and in
every replica with the same settings, and moving over (or back) before the time that is set touches only calls
that have both their times still ahead.

With both unset nothing here runs. A deployment that never stepped in UTC needs neither.
"""
from __future__ import annotations

import heapq
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Iterator, Optional

from vexa_meeting_api.schedule.calendar_sync.rule_walk import RuleWalks

FROM_ENV, UNTIL_ENV = "VEXA_CALENDAR_LOCAL_TIME_FROM", "VEXA_CALENDAR_LOCAL_TIME_UNTIL"

# The parts of an RRULE that name days. Without one the days follow from DTSTART, whichever zone it is in.
_NAMES_DAYS = re.compile(r"\bBY(?:DAY|MONTHDAY|YEARDAY|WEEKNO)=", re.IGNORECASE)


def local_time_changeover(env=None) -> Optional[tuple]:
    """``(begins, ends)`` from the two settings (``ends`` is ``None`` when it is unset), or ``None`` when both
    are. Raises ``ValueError`` for anything but ISO-8601 times with an offset, since a time without one would
    be read hours off, and for an end without a beginning. The boot calls this once, so such a value refuses
    the boot."""
    env = os.environ if env is None else env
    times = []
    for key in (FROM_ENV, UNTIL_ENV):
        value = (env.get(key) or "").strip()
        try:
            at = datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None
        except ValueError:
            at = None
        if value and (at is None or at.tzinfo is None):
            raise ValueError(f"{key}={value!r} is not an ISO-8601 time with an offset (2027-01-01T04:00:00Z)")
        times.append(at)
    begins, ends = times
    if begins is None and ends is not None:
        raise ValueError(f"{UNTIL_ENV} is set without {FROM_ENV}")
    return (begins, ends) if begins else None


class TwoReadings:
    """One series read both ways. ``own=True`` is the event's own timezone, ``own=False`` stepping in UTC."""

    # No call has its two times this far apart: at most a day and a clock change.
    _APART = timedelta(days=2)

    def __init__(self, rule: str, seed: datetime, walks: RuleWalks):
        in_utc = seed.astimezone(timezone.utc)
        self._walks = walks
        self._series = {True: walks.rule(rule, seed), False: walks.rule(rule, in_utc)}
        self._zone, self._offset = seed.tzinfo, seed.utcoffset()
        # Each reading looks for the days a rule names on its own calendar, and those can be a day apart.
        self._days_apart = seed.date() - in_utc.date() if _NAMES_DAYS.search(rule) else timedelta(0)

    def dates(self, since: datetime, until: datetime, changeover: tuple) -> Iterator[tuple]:
        """The calls planned for ``since`` or later, in order → ``(at, also_at)``, both UTC: the time a call is
        planned at, and ``_also_at``. The last ones are those whose earlier time is ``until``."""
        begins, ends = changeover
        stretches = [(False, None, begins), (True, begins, ends)] + ([(False, ends, None)] if ends else [])
        return heapq.merge(*(self._stretch(since, until, *stretch) for stretch in stretches),
                           key=lambda call: call[0])

    def _stretch(self, since: datetime, until: datetime, own: bool,
                 begin: Optional[datetime], end: Optional[datetime]) -> Iterator[tuple]:
        """What one reading plans of the calls whose earlier time is from ``begin`` on and before ``end``."""
        for date in self._walks.dates(self._series[own], max(since, begin or since)):
            wall_clock = date.replace(tzinfo=None) + (timedelta(0) if own else self._offset)
            at, also_at = self._times(wall_clock)[own], self._also_at(wall_clock, own)
            if at > min(until, end or until) + self._APART:
                return
            first = min(at, also_at or at)
            if (begin is None or first >= begin) and (end is None or first < end) and first <= until:
                yield at, also_at

    def _has(self, own: bool, at: datetime) -> bool:
        return self._walks.has(self._series[own], at)

    def _times(self, wall_clock: datetime) -> dict:
        """When a wall-clock hour is, in each reading. At most the clock change apart."""
        return {True: wall_clock.replace(tzinfo=self._zone).astimezone(timezone.utc),
                False: (wall_clock - self._offset).replace(tzinfo=timezone.utc)}

    def _also_at(self, wall_clock: datetime, own: bool) -> Optional[datetime]:
        """The time the other reading has the same call at, when that is another time: at the same wall-clock
        hour or, when the two readings have the call on different days, on the day the rule names. ``None``
        when the other reading does not have the call."""
        at, other = self._times(wall_clock)[own], self._times(wall_clock)[not own]
        if self._has(not own, at):
            return None     # a time both readings have (every hour of an hourly series) is one call, with one time
        if self._has(not own, other):
            return other
        if self._days_apart:
            named = self._times(wall_clock + (self._days_apart if own else -self._days_apart))
            if self._has(not own, named[not own]) and not self._has(own, named[own]):
                return named[not own]   # had this reading that hour too, it would be that hour's call
        return None
