"""calendar_sync.occurrences — a repeating event is walked from close before the window, with the same dates.

An event that repeats often and began long ago would otherwise be walked through every date since its first one
at every sync. Each case here compares ``next_occurrence`` with a walk from the event's first date, over many
windows: the dates must be the same, with excluded dates, ``UNTIL``, ``COUNT``, week starts and clock changes.
"""
from __future__ import annotations

import time as clock
from datetime import datetime, timedelta, timezone
from itertools import takewhile

import pytest
from dateutil.rrule import rrulestr
from icalendar import Calendar

from vexa_meeting_api.schedule.calendar_sync.occurrences import (
    _through_its_last_day, as_utc, next_occurrence)

HOUR, DAY = timedelta(hours=1), timedelta(days=1)
NOW = datetime(2026, 12, 24, 20, 0, tzinfo=timezone.utc)


def _comp(start: str, rrule: str, *, tzid: str | None = None, extra: tuple = ()):
    dtstart = f"DTSTART;TZID={tzid}:{start}" if tzid else f"DTSTART:{start}"
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//test//EN", "BEGIN:VEVENT", "UID:series-1",
             "DTSTAMP:20260101T000000Z", dtstart, f"RRULE:{rrule}", *extra, "END:VEVENT", "END:VCALENDAR"]
    return next(iter(Calendar.from_ical("\r\n".join(lines) + "\r\n").walk("VEVENT")))


def _from_first_date(comp, window_start: datetime, window_end: datetime, skip: set | None = None):
    """The first date in the window, walked from the event's first date."""
    raw = comp.get("DTSTART").dt
    dtstart = as_utc(raw)
    seed = raw if isinstance(raw, datetime) and raw.tzinfo else dtstart
    rule = rrulestr(_through_its_last_day(comp.get("RRULE").to_ical().decode(), seed), dtstart=seed)
    excluded = set(skip or ())
    prop = comp.get("EXDATE")
    for ex in (prop if isinstance(prop, list) else [prop] if prop else []):
        excluded.update(as_utc(d.dt) for d in ex.dts)
    dates = takewhile(lambda at: at <= window_end, map(as_utc, rule.xafter(window_start, inc=True)))
    return next((at for at in dates if at not in excluded), None)


def _windows(around: datetime, count: int = 40, apart: timedelta = timedelta(hours=7, minutes=13)):
    """Windows whose starts fall at every phase of a day and a week around ``around``, each two weeks long
    and each one hour long."""
    for i in range(-count // 2, count // 2):
        start = around + i * apart
        yield start, start + 14 * DAY
        yield start, start + HOUR


def _same_as_from_first_date(comp, around: datetime = NOW, skip: set | None = None, **windows) -> int:
    """Every window gives the walk's date; the number of windows that had one."""
    found = 0
    for start, end in _windows(around, **windows):
        expected = _from_first_date(comp, start, end, skip)
        assert next_occurrence(comp, window_start=start, window_end=end, skip=skip) == (expected, None), (start, end)
        found += expected is not None
    return found


CASES = {
    "daily": ("20240305T090000Z", "FREQ=DAILY", None),
    "daily in a zone": ("20240305T090000", "FREQ=DAILY", "Europe/Madrid"),
    "daily, two hours a day": ("20240305T120000", "FREQ=DAILY;BYHOUR=9,17", "Europe/Madrid"),
    "every third day": ("20240305T090000", "FREQ=DAILY;INTERVAL=3", "America/New_York"),
    "weekdays by the day": ("20240305T090000", "FREQ=DAILY;BYDAY=MO,TU,WE,TH,FR", "Europe/Madrid"),
    "hourly": ("20260605T081500Z", "FREQ=HOURLY", None),
    "every fifth hour": ("20260605T081500", "FREQ=HOURLY;INTERVAL=5", "Europe/Madrid"),
    "hourly in working hours": ("20260605T081500", "FREQ=HOURLY;INTERVAL=2;BYHOUR=8,10,12,14,16",
                                "Europe/Berlin"),
    "minutely": ("20261201T000000Z", "FREQ=MINUTELY;INTERVAL=45", None),
    "every seventh minute": ("20261215T000000", "FREQ=MINUTELY;INTERVAL=7", "Asia/Kolkata"),
    "weekly": ("20240305T090000", "FREQ=WEEKLY", "Europe/Madrid"),
    "every second week, three days": ("20240305T090000", "FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,WE,FR",
                                      "Europe/Madrid"),
    "every fourth week, last weekday of it": ("20240305T090000",
                                             "FREQ=WEEKLY;INTERVAL=4;BYDAY=MO,TU,WE,TH,FR;BYSETPOS=-1",
                                             "Europe/London"),
    "monthly": ("20240131T090000", "FREQ=MONTHLY", "Europe/Madrid"),
}


@pytest.mark.parametrize("name", CASES)
def test_dates_are_those_of_the_walk_from_the_first_date(name):
    start, rule, tzid = CASES[name]
    assert _same_as_from_first_date(_comp(start, rule, tzid=tzid)) > 0


@pytest.mark.parametrize("wkst", ["MO", "SU"])
def test_week_start_keeps_the_weeks_of_the_series(wkst):
    """With INTERVAL=2 the week start decides which Sundays belong to the series' weeks."""
    comp = _comp("20240306T090000", f"FREQ=WEEKLY;INTERVAL=2;BYDAY=TU,SU;WKST={wkst}", tzid="Europe/Madrid")
    assert _same_as_from_first_date(comp, count=60, apart=timedelta(hours=11)) > 0


def test_the_two_week_starts_differ():
    """The case above would hold for either week start if they gave the same dates."""
    def dates(wkst):
        comp = _comp("20240306T090000", f"FREQ=WEEKLY;INTERVAL=2;BYDAY=TU,SU;WKST={wkst}", tzid="Europe/Madrid")
        return [next_occurrence(comp, window_start=NOW + i * DAY, window_end=NOW + (i + 1) * DAY)[0]
                for i in range(28)]
    assert dates("MO") != dates("SU")


@pytest.mark.parametrize("change", [datetime(2027, 3, 28, 1, tzinfo=timezone.utc),
                                   datetime(2026, 10, 25, 1, tzinfo=timezone.utc)],
                         ids=["spring", "autumn"])
@pytest.mark.parametrize("start,rule", [
    ("20240305T023000", "FREQ=DAILY"),
    ("20240305T090000", "FREQ=DAILY;INTERVAL=2"),
    ("20260905T003000", "FREQ=HOURLY"),
    ("20260905T001500", "FREQ=HOURLY;INTERVAL=3"),
    ("20261020T000000", "FREQ=MINUTELY;INTERVAL=20"),
    ("20240303T023000", "FREQ=WEEKLY;BYDAY=SU"),
], ids=["daily in the hour that is skipped", "every second day", "hourly", "every third hour",
        "every twentieth minute", "sundays in the hour that is skipped"])
def test_clock_change_in_the_event_zone(change, start, rule):
    comp = _comp(start, rule, tzid="Europe/Madrid")
    assert _same_as_from_first_date(comp, around=change, count=30, apart=timedelta(minutes=97)) > 0


@pytest.mark.parametrize("until", ["20270110", "20270110T080000Z", "20261230", "20261224T150000Z"])
@pytest.mark.parametrize("rule", ["FREQ=DAILY", "FREQ=HOURLY;INTERVAL=4", "FREQ=WEEKLY;BYDAY=MO,TH"])
def test_until(rule, until):
    comp = _comp("20240305T090000", f"{rule};UNTIL={until}", tzid="Europe/Madrid")
    _same_as_from_first_date(comp)


def test_until_ends_the_series_before_the_window():
    comp = _comp("20240305T090000", "FREQ=HOURLY;UNTIL=20261201T000000Z", tzid="Europe/Madrid")
    assert next_occurrence(comp, window_start=NOW, window_end=NOW + 14 * DAY) == (None, None)


@pytest.mark.parametrize("count", [100, 1000, 25000])
@pytest.mark.parametrize("rule", ["FREQ=DAILY", "FREQ=HOURLY", "FREQ=WEEKLY;BYDAY=MO,WE"])
def test_count_walks_from_the_first_date(rule, count):
    """A COUNT is counted from the first date, so these are walked as before: the count ends where it ends."""
    comp = _comp("20240305T090000", f"{rule};COUNT={count}", tzid="Europe/Madrid")
    _same_as_from_first_date(comp, count=10)


def test_count_that_reaches_the_window():
    """Daily from 5 March 2024, 1024 dates: the last is 23 Dec 2026 at 09:00, the day before NOW."""
    comp = _comp("20240305T090000Z", "FREQ=DAILY;COUNT=1024")
    assert next_occurrence(comp, window_start=NOW - 2 * DAY, window_end=NOW)[0] == datetime(
        2026, 12, 23, 9, tzinfo=timezone.utc)
    assert next_occurrence(comp, window_start=NOW - 15 * HOUR, window_end=NOW + 14 * DAY) == (None, None)


def test_excluded_dates_stay_excluded():
    excluded = [NOW.replace(hour=0) + i * DAY for i in (-1, 0, 1, 2, 5)]
    exdate = "EXDATE;TZID=Europe/Madrid:" + ",".join(
        at.astimezone(timezone(HOUR)).strftime("%Y%m%dT090000") for at in excluded)
    comp = _comp("20240305T090000", "FREQ=DAILY", tzid="Europe/Madrid", extra=(exdate,))
    assert _same_as_from_first_date(comp, apart=timedelta(hours=5)) > 0
    assert next_occurrence(comp, window_start=NOW - DAY, window_end=NOW + 14 * DAY)[0] == datetime(
        2026, 12, 27, 8, tzinfo=timezone.utc)


def test_dates_of_overrides_are_skipped():
    skip = {datetime(2026, 12, 25, 8, tzinfo=timezone.utc), datetime(2026, 12, 26, 8, tzinfo=timezone.utc)}
    comp = _comp("20240305T090000", "FREQ=DAILY", tzid="Europe/Madrid")
    assert _same_as_from_first_date(comp, skip=skip) > 0


def test_all_day_series():
    comp = _comp("20240305", "FREQ=DAILY;INTERVAL=2")
    assert _same_as_from_first_date(comp) > 0


@pytest.mark.parametrize("start,rule,tzid", [
    ("20120305T090000", "FREQ=DAILY", "Europe/Madrid"),
    ("20120305T090000", "FREQ=DAILY;INTERVAL=3;BYDAY=MO,TU,WE,TH,FR", "Europe/Madrid"),
    ("20140105T081500", "FREQ=HOURLY;INTERVAL=2", "Europe/Madrid"),
    ("20150105T081500Z", "FREQ=WEEKLY;INTERVAL=3;BYDAY=TU,SA;WKST=SU", None),
], ids=["daily", "every third weekday", "every second hour", "every third week"])
def test_event_older_than_ten_years(start, rule, tzid):
    comp = _comp(start, rule, tzid=tzid)
    assert _same_as_from_first_date(comp, count=6) > 0


def test_old_minutely_event_is_not_walked_from_its_first_date():
    """Every minute since 2006 is about ten million dates; from near the window it is a few thousand. Its date is
    the minute at or after the window's start."""
    comp = _comp("20060101T000000", "FREQ=MINUTELY", tzid="Europe/Madrid")
    began = clock.monotonic()
    for i in range(20):
        start = NOW + i * timedelta(seconds=37)
        at, _ = next_occurrence(comp, window_start=start, window_end=start + 14 * DAY)
        assert at == start.replace(second=0) + (timedelta(minutes=1) if start.second else timedelta(0))
    assert clock.monotonic() - began < 5
