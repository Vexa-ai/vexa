"""The bounds on walking a repeating event's rule (``rule_walk.py``), and that ordinary events are far inside them."""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

import pytest

from vexa_meeting_api.schedule.calendar_sync import parse_ics, rule_walk
from vexa_meeting_api.schedule.calendar_sync.rule_walk import RuleWalks, UnreadableRule
from vexa_meeting_api.schedule.calendar_sync.tests.test_sync import NOW, _event, _ics

FREQUENCIES = ["YEARLY", "MONTHLY", "WEEKLY", "DAILY", "HOURLY", "MINUTELY", "SECONDLY"]
CHANGING_OVER = (NOW - timedelta(days=60), None)


def _next(rrule, *, start="20260701T150000Z", changeover=None):
    parsed = parse_ics(_ics(_event(uid="a series", start=start, rrule=rrule), _event(uid="another")), now=NOW,
                       changeover=changeover)
    assert "another" in [ev["uid"] for ev in parsed["events"]]      # the feed's other events are planned all the same
    if parsed.get("unreadable_uids"):
        assert parsed["unreadable_uids"] == ["a series"] and parsed["cancelled_uids"] == []
        return UnreadableRule
    return next((ev["scheduled_at"] for ev in parsed["events"] if ev["uid"] == "a series"), None)


@pytest.mark.parametrize("changeover", [None, CHANGING_OVER], ids=["", "changing over"])
@pytest.mark.parametrize("start, rrule, expected", [
    ("19700101T090000Z", "FREQ=YEARLY;BYMONTH=7;BYMONTHDAY=15", "2026-07-15T09:00:00+00:00"),
    ("19700131T090000Z", "FREQ=MONTHLY;BYDAY=2TU", "2026-07-14T09:00:00+00:00"),
    ("19700101T090000Z", "FREQ=DAILY", "2026-07-09T09:00:00+00:00"),
    ("19700101T090000Z", "FREQ=DAILY;COUNT=30000", "2026-07-09T09:00:00+00:00"),
    ("20000103T090000Z", "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR;COUNT=10000", "2026-07-09T09:00:00+00:00"),
    ("20210101T000000Z", "FREQ=HOURLY;COUNT=100000", "2026-07-08T12:00:00+00:00"),
    ("20260701T000000Z", "FREQ=MINUTELY;INTERVAL=15", "2026-07-08T11:45:00+00:00"),
])
def test_an_ordinary_series_of_any_age_is_planned(start, rrule, expected, changeover):
    assert _next(rrule, start=start, changeover=changeover) == expected


@pytest.mark.parametrize("frequency", FREQUENCIES)
def test_every_step_counts(frequency, monkeypatch):
    monkeypatch.setattr(rule_walk, "MAX_STEPS", 300)        # more than the dates the rule gives
    assert _next(f"FREQ={frequency};BYMONTH=2;BYMONTHDAY=29;COUNT=200", start="10000101T000000Z") is UnreadableRule


@pytest.mark.parametrize("frequency", FREQUENCIES)
def test_every_date_counts(frequency, monkeypatch):
    monkeypatch.setattr(rule_walk, "MAX_STEPS", 200)
    assert _next(f"FREQ={frequency};COUNT=100000;BYMINUTE=0,1,2,3,4,5,6,7,8,9", start="10000101T000000Z") is UnreadableRule


def test_the_steps_of_one_rule_fit_in_the_time_of_a_feed():
    walks, began = RuleWalks(), time.thread_time()
    with pytest.raises(UnreadableRule), walks.of_one_event():
        next(walks.dates(walks.rule("FREQ=MINUTELY", datetime(1, 1, 1)), datetime.max))
    assert time.thread_time() - began < rule_walk.MAX_SECONDS


def test_a_rule_may_name_every_day_of_the_year_and_not_be_much_longer():
    days = ",".join(str(day) for day in range(1, 367))
    assert _next(f"FREQ=YEARLY;BYYEARDAY={days}") == "2026-07-08T15:00:00+00:00"
    assert _next(f"FREQ=YEARLY;BYYEARDAY={','.join([days] * 4)}") is UnreadableRule


def test_a_rule_names_no_more_times_of_day_than_the_day_has_minutes():
    hours, minutes = ",".join(map(str, range(24))), ",".join(map(str, range(60)))
    assert _next(f"FREQ=DAILY;BYHOUR={hours};BYMINUTE={minutes};BYSECOND=0") == "2026-07-08T11:45:00+00:00"
    assert _next(f"FREQ=DAILY;BYHOUR={hours};BYMINUTE={minutes};BYSECOND=0,30") is UnreadableRule


def test_the_rules_of_one_feed_share_a_bound_on_time_and_one_off_events_do_not_need_it(monkeypatch):
    monkeypatch.setattr(rule_walk, "MAX_SECONDS", 0.05)
    feed = _ics(_event(uid="long", start="19700101T000000Z", rrule="FREQ=HOURLY;COUNT=1000000"),
                _event(uid="after it", rrule="FREQ=WEEKLY"), _event(uid="one-off"))
    began = time.thread_time()
    parsed = parse_ics(feed, now=NOW)
    assert time.thread_time() - began < 1
    assert parsed["unreadable_uids"] == ["long", "after it"]
    assert [ev["uid"] for ev in parsed["events"]] == ["one-off"]


def test_only_the_time_spent_on_the_rules_counts(monkeypatch):
    monkeypatch.setattr(rule_walk, "MAX_SECONDS", 0.05)
    walks, first = RuleWalks(), datetime(2026, 7, 1, tzinfo=timezone.utc)
    for _ in range(3):
        time.sleep(0.03)
        with walks.of_one_event():
            time.sleep(0.06)        # another thread's turn, on a busy machine
            assert walks.has(walks.rule("FREQ=DAILY", first), first + timedelta(days=5))
