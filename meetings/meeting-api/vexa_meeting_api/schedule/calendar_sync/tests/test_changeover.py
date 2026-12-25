"""calendar_sync.changeover — a deployment moves from stepping a series in UTC to the event's own timezone.

``VEXA_CALENDAR_LOCAL_TIME_FROM`` and ``VEXA_CALENDAR_LOCAL_TIME_UNTIL`` say which dates are planned at which
of the two times. The date decides, never the clock: a call has one time at every sync and in every replica,
before the changeover, after it and after going back. So no call gets a second bot, no call loses its bot to
the one before it, and a bot that was called off stays called off.

Drives the SHIPPED parse_ics/sync_user/run_user_sync over the in-memory collector store, OFFLINE.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from vexa_meeting_api.schedule.calendar_sync import local_time_changeover, parse_ics, run_user_sync, sync_user
from vexa_meeting_api.schedule.calendar_sync.occurrences import DEFAULT_LOOKBACK_S
from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore

from vexa_meeting_api.schedule.calendar_sync.tests.test_sync import USER, WINTER, _event, _ics

HOUR, DAY = timedelta(hours=1), timedelta(days=1)


def _dec(day: float, time: str = "00:00") -> datetime:
    """A time of December 2026, UTC. Day 32 is New Year's Day."""
    return datetime.fromisoformat(f"2026-12-01T{time}+00:00") + (day - 1) * DAY


def _with(event: str, *lines: str) -> str:
    return event.replace("END:VEVENT", "".join(f"{line}\r\n" for line in lines) + "END:VEVENT")


# ---- two weeks of a series, read both ways ------------------------------------------------

START, END = _dec(20, "12:00"), _dec(34, "12:00")
AHEAD = (END + 5 * DAY, None)                 # begins after every date in sight: all stepped in UTC
OVER = (START - 2 * DAY, None)                # began before them: all at their own time
BACK = (START - 3 * DAY, START - 2 * DAY)     # ended before them: all stepped again

WEEKDAYS = "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR"


def _series(tzid: str, start: str, rule: str, stepped: str, own: str, days: list) -> tuple:
    """``days``: one pair per call, the day it has stepped in UTC and the day it really is on (``None``: that
    reading has no such call), at the times of day ``stepped`` and ``own``."""
    return (_ics(_event(start=start, tzid=tzid, rrule=rule)),
            [(s and _dec(s, stepped), o and _dec(o, own)) for s, o in days])


SERIES = {
    # Every Wednesday at 15:00 in Madrid, at 10:00 in Santiago. Made in July.
    "an hour early": _series("Europe/Madrid", "20260701T150000", "FREQ=WEEKLY;BYDAY=WE",
                             "13:00", "14:00", [(23, 23), (30, 30)]),
    "an hour late": _series("America/Santiago", "20260701T100000", "FREQ=WEEKLY;BYDAY=WE",
                            "14:00", "13:00", [(23, 23), (30, 30)]),
    "made in winter": _series("Europe/Madrid", "20261104T150000", "FREQ=WEEKLY;BYDAY=WE",
                              "14:00", "14:00", [(23, 23), (30, 30)]),
    # Monday 00:30 in Madrid is Sunday in UTC. Thursday 17:00 in Los Angeles is Friday in UTC.
    "a day late": _series("Europe/Madrid", "20260706T003000", "FREQ=WEEKLY;BYDAY=MO",
                          "22:30", "23:30", [(21, 20), (28, 27)]),
    "a day early": _series("America/Los_Angeles", "20260702T170000", "FREQ=WEEKLY;BYDAY=TH",
                           "00:00", "01:00", [(24, 25), (31, 32)]),
    "a day early in New York": _series("America/New_York", "20260701T193000", "FREQ=WEEKLY;BYDAY=WE",
                                       "23:30", "00:30", [(23, 24), (30, 31)]),
    "a day of the month": _series("America/Los_Angeles", "20260728T170000", "FREQ=MONTHLY;BYMONTHDAY=28",
                                  "00:00", "01:00", [(28, 29)]),
    # Made in winter, or where the clocks never change: exactly a day apart.
    "a day late, made in winter": _series("Europe/Madrid", "20261105T003000", "FREQ=WEEKLY;BYDAY=TH",
                                          "23:30", "23:30", [(24, 23), (31, 30)]),
    "a day late in Tokyo": _series("Asia/Tokyo", "20260702T083000", "FREQ=WEEKLY;BYDAY=TH",
                                   "23:30", "23:30", [(24, 23), (31, 30)]),
    "a day of the month in Tokyo": _series("Asia/Tokyo", "20260724T083000", "FREQ=MONTHLY;BYMONTHDAY=24",
                                           "23:30", "23:30", [(24, 23)]),
    "the first Friday in Tokyo": _series("Asia/Tokyo", "20260703T083000", "FREQ=MONTHLY;BYDAY=1FR",
                                         "23:30", "23:30", [(32, 31)]),
    # Thursday 09:00 in Sydney is Wednesday in UTC, an hour earlier in its summer: 25 hours apart.
    "a day late in Sydney": _series("Australia/Sydney", "20260702T090000", "FREQ=WEEKLY;BYDAY=TH",
                                    "23:00", "22:00", [(24, 23), (31, 30)]),
    # Saturday and Sunday at 01:00 in Madrid. Stepped in UTC, Saturday's time is an hour before Sunday's call:
    # that is Sunday's. Saturday's own call and the stepped Sunday have no other time.
    "weekend nights": _series("Europe/Madrid", "20260704T010000", "FREQ=WEEKLY;BYDAY=SA,SU", "23:00", "00:00",
                              [(20, None), (None, 26), (26, 27), (27, None), (None, 33), (33, 34)]),
    "no day named": _series("America/Los_Angeles", "20260702T170000", "FREQ=WEEKLY",
                            "00:00", "01:00", [(25, 25), (32, 32)]),
    # Tuesday and Thursday: the call before Thursday's is nearer to its stepped time than Thursday's is.
    "two evenings": _series("America/Los_Angeles", "20260702T170000", "FREQ=WEEKLY;BYDAY=TU,TH",
                            "00:00", "01:00", [(22, 23), (24, 25), (29, 30), (31, 32)]),
    # Neighbouring days: stepped in UTC, a call has the day of the one beside it.
    "neighbouring evenings": _series("America/Los_Angeles", "20260706T170000", "FREQ=WEEKLY;BYDAY=MO,TU",
                                     "00:00", "01:00",
                                     [(21, None), (22, 22), (None, 23), (28, None), (29, 29), (None, 30)]),
    "weekdays at midnight": _series("Europe/Madrid", "20260706T003000", WEEKDAYS, "22:30", "23:30",
                                    [(None, 20), (21, 21), (22, 22), (23, 23), (24, 24), (25, None),
                                     (None, 27), (28, 28), (29, 29), (30, 30), (31, 31), (32, None)]),
    "weekday evenings": _series("America/Los_Angeles", "20260706T170000", WEEKDAYS, "00:00", "01:00",
                                [(21, None), (22, 22), (23, 23), (24, 24), (25, 25), (None, 26),
                                 (28, None), (29, 29), (30, 30), (31, 31), (32, 32), (None, 33)]),
    "weekday evenings, made in winter": _series("America/Los_Angeles", "20260105T170000", WEEKDAYS, "01:00", "01:00",
                                                [(21, None), (22, 22), (23, 23), (24, 24), (25, 25), (None, 26),
                                                 (28, None), (29, 29), (30, 30), (31, 31), (32, 32), (None, 33)]),
    "weekday mornings in Tokyo": _series("Asia/Tokyo", "20260706T080000", WEEKDAYS, "23:00", "23:00",
                                         [(None, 20), (21, 21), (22, 22), (23, 23), (24, 24), (25, None),
                                          (None, 27), (28, 28), (29, 29), (30, 30), (31, 31), (32, None)]),
    # Monday 00:30, every other week: in UTC the series starts in the week before, and skips the other ones.
    "every other week": _series("Europe/Madrid", "20260706T003000", "FREQ=WEEKLY;INTERVAL=2;BYDAY=MO",
                                "22:30", "23:30", [(None, 20), (28, None)]),
}
each_series = pytest.mark.parametrize("name", SERIES)


def _plan(name: str, changeover: tuple) -> list:
    """The rule itself, over the table: of a call's two times the earlier one decides."""
    begins, ends = changeover
    plan = set()
    for stepped, own in SERIES[name][1]:
        first = min(at for at in (stepped, own) if at)
        plan.add(own if begins <= first and (ends is None or first < ends) else stepped)
    return sorted(plan - {None})


def _settings(name: str) -> list:
    """Settings that fall on, just after and between the times of the calls in the middle, and the way back
    before, at and after each."""
    calls = SERIES[name][1]
    times = [at for call in calls[max(0, len(calls) // 2 - 2):][:4] for at in call if at]
    around = sorted({at + later for at in times for later in (0 * HOUR, timedelta(minutes=1), 12 * HOUR)})
    return [(begins, None) for begins in around] + [
        (begins, begins + later) for begins in around[::3]
        for later in (0 * HOUR, -2 * DAY, 12 * HOUR, DAY, 5 * DAY)]


def _planned(feed: str, now: datetime, changeover):
    events = parse_ics(feed, now=now, changeover=changeover)["events"]
    return datetime.fromisoformat(events[0]["scheduled_at"]) if events else None


def _walk(feed: str, changeover, start: datetime = START, end: datetime = END) -> list:
    """Every time the series is planned at, as one date after the other is over."""
    now, seen = start, []
    while (at := _planned(feed, now, changeover)) is not None and at < end:
        seen.append(at)
        now = at + timedelta(seconds=DEFAULT_LOOKBACK_S + 1)
    return seen


@each_series
def test_of_the_two_times_of_a_call_the_earlier_one_decides(name):
    for changeover in _settings(name):
        planned = _walk(SERIES[name][0], changeover)
        assert planned == _plan(name, changeover), changeover
        for call in SERIES[name][1]:
            if None not in call:
                assert len(set(call) & set(planned)) == 1, (changeover, call)


@each_series
def test_the_answer_does_not_depend_on_when_it_is_asked(name):
    for changeover in _settings(name)[::9]:
        plan = _plan(name, changeover)
        for step in range(0, 14 * 24 * 4, 37):
            now = START + step * timedelta(minutes=15)
            ahead = [at for at in plan if at >= now - timedelta(seconds=DEFAULT_LOOKBACK_S)]
            planned = _planned(SERIES[name][0], now, changeover)
            assert (planned if planned is None or planned < END else None) == (ahead[0] if ahead else None), now


@each_series
def test_without_a_changeover_a_series_has_its_own_times(name):
    feed, calls = SERIES[name]
    assert _walk(feed, None) == [own for _, own in calls if own]
    parsed = parse_ics(feed, now=START)
    assert set(parsed) == {"events", "cancelled_uids", "since"} and "also_at" not in parsed["events"][0]


@pytest.mark.parametrize("tzid", ["Europe/Madrid", "America/Santiago"])
def test_an_hourly_series_keeps_every_hour(tzid):
    # An hour off is the next hour's call: both readings have every hour.
    feed = _ics(_event(start="20260901T150000", tzid=tzid, rrule="FREQ=HOURLY"))
    hours = [_dec(23, "21:00") + n * HOUR for n in range(8)]
    for minutes in (-1, 0, 1):
        begins = _dec(24) + minutes * timedelta(minutes=1)
        for changeover in ((begins, None), (begins - 2 * HOUR, begins), (begins, begins - 2 * HOUR)):
            assert _walk(feed, changeover, hours[0], hours[-1] + timedelta(minutes=1)) == hours


@pytest.mark.parametrize("changeover", [AHEAD, OVER, (_dec(24), None)], ids=["ahead", "over", "across"])
async def test_each_hour_of_an_hourly_series_is_its_own_call(changeover):
    # The hour before was served. That is not this hour's call at its other time.
    feed = _ics(_event(start="20260901T150000", tzid="Europe/Madrid", rrule="FREQ=HOURLY"))
    store, sent, now = InMemoryTranscriptStore(), [], _dec(23, "20:50")
    while now < _dec(24, "03:00"):
        (row,) = await _sync(store, feed, changeover, now)
        sent.append(datetime.fromisoformat(row["data"]["scheduled_at"]))
        store._meetings[row["id"]].update(status="completed")
        store._meetings[row["id"]]["data"]["completion_reason"] = "left_alone"
        now = sent[-1] + timedelta(seconds=DEFAULT_LOOKBACK_S + 1)
    assert sent == [_dec(23, "21:00") + n * HOUR for n in range(7)]


def test_a_call_at_an_hour_the_clocks_jump_over_has_one_time():
    # Midnight of 5 September 2027 does not exist in Santiago: 04:00 UTC. Stepped in UTC the call is at 03:00.
    feed = _ics(_event(start="20261001T000000", tzid="America/Santiago", rrule="FREQ=DAILY"))
    third = datetime(2027, 9, 3, 12, tzinfo=timezone.utc)
    jump = datetime(2027, 9, 5, 3, tzinfo=timezone.utc)
    for minutes, hours in ((0, 1), (1, 0), (60, 0), (61, 0)):
        changeover = (jump + minutes * timedelta(minutes=1), None)
        assert _walk(feed, changeover, third, third + 3 * DAY) == [jump - DAY, jump + hours * HOUR, jump + DAY]


def test_a_date_is_not_lost_at_the_edge_of_the_horizon():
    # Its stepped time is inside the 14 days, its own is not yet: changing over must not drop the row.
    feed = _ics(_event(start="20260723T150000", tzid="Europe/Madrid", rrule="FREQ=MONTHLY"))
    now = _dec(9, "13:30")
    assert _planned(feed, now, AHEAD) == _dec(23, "13:00")
    assert _planned(feed, now, (now, None)) == _dec(23, "14:00")


# ---- bots: one call after the other -------------------------------------------------------

def _ended(store, at, status: str = "failed", **data) -> int:
    return store.seed_meeting(
        user_id=USER, platform="google_meet", native_meeting_id="abc-defg-hij", status=status,
        data={"calendar_uid": "uid-1", "auto_join": True, "completion_reason": "stopped",
              "scheduled_at": at if isinstance(at, str) else at.isoformat(), **data})


async def _bots(feed: str, changeover, *, called_off=None, ended=("completed", None)) -> list:
    """When a bot is sent over the two weeks, each one done before the next call. ``called_off``: a planned
    call the person cancelled days ahead. ``ended``: the status and reason every visit ends with."""
    store = InMemoryTranscriptStore()
    if called_off:
        _ended(store, called_off, stop_requested=True)
    now, sent = START, []
    while now < END:
        rows = await _sync(store, feed, changeover, now)
        if rows:
            (row,) = rows
            at = datetime.fromisoformat(row["data"]["scheduled_at"])
            if at < END:
                sent.append(at)
            store._meetings[row["id"]]["status"] = ended[0]
            store._meetings[row["id"]]["data"]["completion_reason"] = ended[1]
            now = at + timedelta(seconds=DEFAULT_LOOKBACK_S + 1)
        else:
            now += timedelta(minutes=30)
    return sent


async def _sync(store, feed: str, changeover, now: datetime = WINTER) -> list:
    await sync_user(store, USER, parse_ics(feed, now=now, changeover=changeover))
    return [row for row in await store.list_meetings(USER) if row["status"] == "scheduled"]


@pytest.mark.parametrize("changeover", [AHEAD, OVER, BACK, None], ids=["ahead", "over", "back", "none"])
@each_series
async def test_every_call_gets_its_bot(name, changeover):
    feed, calls = SERIES[name]
    own = changeover in (OVER, None)
    assert await _bots(feed, changeover) == [call[own] for call in calls if call[own]]


@pytest.mark.parametrize("ended", [("completed", "left_alone"), ("failed", "join_failure")], ids=["served", "failed"])
@each_series
async def test_every_call_gets_its_bot_at_one_time_across_the_changeover(name, ended):
    for changeover in _settings(name)[::5]:
        assert await _bots(SERIES[name][0], changeover, ended=ended) == _plan(name, changeover), changeover


@pytest.mark.parametrize("changeover", [OVER, BACK], ids=["over", "back"])
@each_series
async def test_a_bot_called_off_ahead_stays_called_off_and_only_that_one(name, changeover):
    feed, calls = SERIES[name]
    own = changeover is OVER
    for call in calls:
        if call[not own]:   # planned at its other time, cancelled there, and then the changeover (or back)
            assert await _bots(feed, changeover, called_off=call[not own]) == [
                other[own] for other in calls if other[own] and other is not call], call


# ---- rows through a changeover and back ---------------------------------------------------

WEEKLY = _event(start="20260701T150000", tzid="Europe/Madrid", rrule="FREQ=WEEKLY;BYDAY=WE")
STEPPED, OWN = "2026-12-23T13:00:00+00:00", "2026-12-23T14:00:00+00:00"


async def _switch_off(store, meeting_id: int) -> None:
    await store.update_planned_meeting(USER, meeting_id, {"auto_join": False, "auto_join_user_set": True})


async def test_a_planned_row_moves_over_and_back_with_the_persons_choice_on_it():
    store = InMemoryTranscriptStore()
    (row,) = await _sync(store, _ics(WEEKLY), AHEAD)
    await _switch_off(store, row["id"])
    # AHEAD and OVER in turn: replicas from before and after a rollout, side by side
    for changeover, at in ((OVER, OWN), (AHEAD, STEPPED), (OVER, OWN), (BACK, STEPPED), (OVER, OWN),
                           ((WINTER + DAY, WINTER), STEPPED)):
        (now_,) = await _sync(store, _ics(WEEKLY), changeover)
        assert (now_["id"], now_["data"]["scheduled_at"], now_["data"]["auto_join"]) == (row["id"], at, False)


async def test_without_a_changeover_only_the_planned_time_counts():
    store = InMemoryTranscriptStore()
    _ended(store, STEPPED)
    (row,) = await _sync(store, _ics(WEEKLY), None)
    assert row["data"]["scheduled_at"] == OWN


@pytest.mark.parametrize("changeover", [None, AHEAD, OVER, BACK], ids=["none", "ahead", "over", "back"])
async def test_a_moved_date_is_its_own_call_in_both_readings(changeover):
    # Moved in the calendar from 15:00 to 17:00. Stepped in UTC the original stays planned beside it; a bot
    # that was stopped there does not keep the real call from getting one, before the changeover or after.
    moved = _with(_event(start="20261223T170000", tzid="Europe/Madrid"),
                  "RECURRENCE-ID;TZID=Europe/Madrid:20261223T150000")
    store = InMemoryTranscriptStore()
    _ended(store, STEPPED)
    (row,) = await _sync(store, _ics(WEEKLY, moved), changeover, now=_dec(23, "13:20"))
    assert row["data"]["scheduled_at"] == "2026-12-23T16:00:00+00:00"


@pytest.mark.parametrize("changeover, ended_at", [(OVER, STEPPED), (BACK, OWN)], ids=["over", "back"])
async def test_a_call_that_ended_at_its_other_time_takes_over_no_plan_on_its_link(changeover, ended_at):
    store = InMemoryTranscriptStore()
    _ended(store, ended_at)
    plan = store.seed_meeting(
        user_id=USER, platform="google_meet", native_meeting_id="abc-defg-hij", status="scheduled",
        data={"scheduled_at": "2026-12-25T09:00:00+00:00", "auto_join": True, "calendar_uid": "uid-2"})
    for _ in range(2):
        (row,) = await _sync(store, _ics(WEEKLY, _event(uid="uid-2", start="20261225T090000Z")), changeover)
        assert (row["id"], row["data"]["scheduled_at"], row["data"]["calendar_uid"]) == (
            plan, "2026-12-25T09:00:00+00:00", "uid-2")


# ---- a finished call, and the other rows of its series --------------------------------------

NEXT = "2026-12-30T14:00:00+00:00"
WORK = {"calendar_id": "work", "calendar_name": "Work"}


async def _sync_work(store, changeover, now: datetime = WINTER, *, unaware: bool = False) -> list:
    """One sync of the calendar "Work". ``unaware``: by a replica that steps in UTC and knows of no changeover."""
    parsed = parse_ics(_ics(WEEKLY), now=now, changeover=AHEAD if unaware else changeover)
    if unaware:
        for event in parsed["events"]:
            event.pop("also_at", None)
    await sync_user(store, USER, parsed, **WORK)
    return [row for row in await store.list_meetings(USER) if row["status"] == "scheduled"]


def _source(at: str, **data) -> dict:
    return {"calendar_sources": [{"id": "work", "name": "Work", "uid": "uid-1", "auto_join": True}],
            "calendar_uid": "uid-1", "scheduled_at": at, "auto_join": True, **data}


def _plan_row(store, at: str, **data) -> int:
    return store.seed_meeting(user_id=USER, platform="google_meet", native_meeting_id="abc-defg-hij",
                              status="scheduled", data=_source(at, **data))


@pytest.mark.parametrize("order", [1, -1])
async def test_every_call_that_was_called_off_stays_called_off(order):
    # Two Wednesdays, called off in either order. Neither hides the other.
    store = InMemoryTranscriptStore()
    for at in [OWN, NEXT][::order]:
        _ended(store, at, stop_requested=True)
    for now in (WINTER, _dec(24, "09:00"), _dec(30, "14:10")):
        assert await _sync(store, _ics(WEEKLY), None, now) == []
    (row,) = await _sync(store, _ics(WEEKLY), None, _dec(30, "14:16"))
    assert row["data"]["scheduled_at"] == "2027-01-06T14:00:00+00:00"


@pytest.mark.parametrize("changeover, ended_at", [(None, OWN), (OVER, OWN), (OVER, STEPPED), (BACK, STEPPED), (BACK, OWN)])
async def test_the_plan_of_another_date_is_not_moved_onto_a_finished_call(changeover, ended_at):
    store = InMemoryTranscriptStore()
    _ended(store, ended_at, **_source(ended_at, stop_requested=True))
    plan = _plan_row(store, NEXT, calendar_managed=True)
    (row,) = await _sync_work(store, changeover)
    assert (row["id"], row["data"]["scheduled_at"], row["data"]["auto_join"]) == (plan, NEXT, True)


@pytest.mark.parametrize("changeover", [OVER, BACK, AHEAD], ids=["over", "back", "ahead"])
@pytest.mark.parametrize("ended_at", [OWN, STEPPED], ids=["own", "stepped"])
async def test_a_second_plan_for_a_finished_call_goes(changeover, ended_at):
    # Called off at its own time. A replica from before the changeover does not know that time as this call's,
    # and plans the call again.
    store = InMemoryTranscriptStore()
    _ended(store, ended_at, **_source(ended_at, stop_requested=True))
    rows = await _sync_work(store, None, unaware=True)
    assert [row["data"]["scheduled_at"] for row in rows] == ([STEPPED] if ended_at == OWN else [])
    assert await _sync_work(store, changeover) == []


@pytest.mark.parametrize("theirs", [{}, {"auto_join_user_set": True}], ids=["untouched", "set to join"])
@pytest.mark.parametrize("changeover", [None, OVER], ids=["none", "over"])
async def test_the_plan_of_a_date_that_is_gone_goes_when_the_next_call_is_finished(changeover, theirs):
    # Friday the 18th is no date of the series (any more), and Wednesday's call was called off.
    store = InMemoryTranscriptStore()
    _ended(store, OWN, **_source(OWN, stop_requested=True))
    _plan_row(store, "2026-12-18T14:00:00+00:00", calendar_managed=True, **theirs)
    assert await _sync_work(store, changeover, _dec(17, "12:00")) == []


@pytest.mark.parametrize("changeover", [None, OVER], ids=["none", "over"])
async def test_a_switched_off_plan_of_a_date_that_is_gone_stays_with_its_series(changeover):
    # The same, and the user had switched the bot off on Friday's plan: the series keeps that.
    store = InMemoryTranscriptStore()
    _ended(store, OWN, **_source(OWN, stop_requested=True))
    plan = _plan_row(store, "2026-12-18T14:00:00+00:00", calendar_managed=True, auto_join=False, auto_join_user_set=True)
    for now, at in ((_dec(17, "12:00"), OWN), (_dec(23, "14:16"), NEXT)):
        (row,) = await _sync_work(store, changeover, now)
        assert (row["id"], row["data"]["scheduled_at"], row["data"]["auto_join"]) == (plan, at, False)


@pytest.mark.parametrize("changeover, at", [(OVER, OWN), (BACK, STEPPED)], ids=["over", "back"])
@pytest.mark.parametrize("theirs", [
    {"calendar_managed": True, "auto_join_user_set": True},                        # set to join on this row
    {"calendar_managed": True, "auto_join_user_set": True, "auto_join": False},    # set not to
    {"calendar_managed": False},                                                   # planned by hand
], ids=["on", "off", "by hand"])
async def test_a_row_the_user_set_or_planned_again_follows_its_call(changeover, at, theirs):
    store = InMemoryTranscriptStore()
    _ended(store, STEPPED, **_source(STEPPED, stop_requested=True))
    plan = _plan_row(store, STEPPED, **theirs)
    (row,) = await _sync_work(store, changeover)
    assert (row["id"], row["data"]["scheduled_at"]) == (plan, at)
    assert row["data"]["auto_join"] == theirs.get("auto_join", True)


# The last Monday of December is cancelled in the calendar. Stepped in UTC the series misses the exception. At its
# own time it has no such date, and the next one is beyond the horizon.
LAST_MONDAY = _event(start="20260727T120000", tzid="America/Los_Angeles", rrule="FREQ=MONTHLY;BYDAY=-1MO")
CANCELLED_IN_DECEMBER = _with(LAST_MONDAY, "EXDATE;TZID=America/Los_Angeles:20261228T120000")


async def _month_end(store, *, off: bool) -> dict:
    (row,) = await _sync(store, _ics(CANCELLED_IN_DECEMBER), AHEAD)
    assert row["data"]["scheduled_at"] == "2026-12-28T19:00:00+00:00"
    if off:
        await _switch_off(store, row["id"])
    return row


async def test_a_switched_off_row_outlives_the_reading_that_made_it():
    store = InMemoryTranscriptStore()
    row = await _month_end(store, off=True)
    for changeover in (OVER, BACK, OVER, AHEAD, OVER):
        (now_,) = await _sync(store, _ics(CANCELLED_IN_DECEMBER), changeover)
        assert (now_["id"], now_["data"]["scheduled_at"], now_["data"]["auto_join"]) == (
            row["id"], "2026-12-28T19:00:00+00:00", False)


@pytest.mark.parametrize("off, feed, changeover, now", [
    (False, _ics(CANCELLED_IN_DECEMBER), OVER, WINTER),                            # nobody switched it off
    (True, _ics(CANCELLED_IN_DECEMBER), OVER, _dec(28, "19:16")),                  # its time is over
    (True, _ics(_with(LAST_MONDAY, "STATUS:CANCELLED")), OVER, WINTER),            # the series is cancelled
    (True, _ics(), OVER, WINTER),                                                  # the series is gone
    (True, _ics(CANCELLED_IN_DECEMBER), None, WINTER),                             # no changeover
])
async def test_any_other_row_goes_with_its_date(off, feed, changeover, now):
    store = InMemoryTranscriptStore()
    await _month_end(store, off=off)
    assert await _sync(store, feed, changeover, now=now) == []


@pytest.mark.parametrize("calendar_id", [None, "work"])
async def test_a_switched_off_row_does_not_stand_in_the_way_of_another_event_on_its_link(calendar_id):
    # One link holds one planned row. The other event gets the link, armed as its calendar asks, and the row that
    # remembers the choice stays without it.
    store = InMemoryTranscriptStore()

    async def sync(feed, changeover):
        await sync_user(store, USER, parse_ics(feed, now=WINTER, changeover=changeover), calendar_id=calendar_id)
        return await store.list_meetings(USER)

    (row,) = await sync(_ics(CANCELLED_IN_DECEMBER), AHEAD)
    await _switch_off(store, row["id"])
    for _ in range(2):
        rows = await sync(_ics(CANCELLED_IN_DECEMBER, _event(uid="uid-2", start="20261228T100000Z")), OVER)
    assert {row["data"]["calendar_uid"]: (row["native_meeting_id"], row["data"]["auto_join"]) for row in rows} == {
        "uid-1": (None, False), "uid-2": ("abc-defg-hij", True)}


@pytest.mark.parametrize("begins, ends, at", [
    (WINTER, None, OWN), (_dec(23, "13:00"), None, OWN), (_dec(23, "13:01"), None, STEPPED),
    (WINTER - DAY, WINTER, STEPPED)])
async def test_a_sync_that_runs_across_the_time_plans_what_every_other_does(monkeypatch, begins, ends, at):
    # The clock is read before the feed is fetched, and the rows are written after it.
    async def feed(url, client=None):
        return _ics(WEEKLY), None

    monkeypatch.setattr("vexa_meeting_api.schedule.calendar_sync.runner.fetch_ics", feed)
    monkeypatch.setenv("VEXA_CALENDAR_LOCAL_TIME_FROM", begins.isoformat())
    monkeypatch.setenv("VEXA_CALENDAR_LOCAL_TIME_UNTIL", ends.isoformat() if ends else "")
    store = InMemoryTranscriptStore()
    cfg = {"user_id": USER, "ics_url": "https://calendar.example/basic.ics"}
    for seconds in (-30, 30, -30):
        stamp = await run_user_sync(store, cfg, now=WINTER + timedelta(seconds=seconds))
        assert stamp["last_error"] is None
        (row,) = await store.list_meetings(USER)
        assert row["data"]["scheduled_at"] == at


@pytest.mark.parametrize("start, tzid, before, after", [
    # 15:00 in Madrid: the 23rd is still stepped in UTC, the 24th has its own time.
    ("20260701T150000", "Europe/Madrid", _dec(23, "13:00"), _dec(24, "14:00")),
    # 17:00 in Los Angeles: stepped, the call after the 23rd's is exactly at midnight, so it is the first with its own.
    ("20260701T170000", "America/Los_Angeles", _dec(23, "00:00"), _dec(24, "01:00")),
])
@pytest.mark.parametrize("ended", [
    {"status": "completed", "completion_reason": "left_alone"}, {"status": "failed", "completion_reason": "stopped"}])
async def test_a_changeover_at_midnight_from_both_sides(monkeypatch, start, tzid, before, after, ended):
    """The setting as a deployment gives it. The call before midnight ends; the one after it is planned once, at one
    time, by syncs just before and just after midnight, and neither side plans the ended call again."""
    async def feed(url, client=None):
        return _ics(_event(start=start, tzid=tzid, rrule="FREQ=DAILY")), None

    monkeypatch.setattr("vexa_meeting_api.schedule.calendar_sync.runner.fetch_ics", feed)
    monkeypatch.setenv("VEXA_CALENDAR_LOCAL_TIME_FROM", "2026-12-24T00:00:00Z")
    monkeypatch.delenv("VEXA_CALENDAR_LOCAL_TIME_UNTIL", raising=False)
    store = InMemoryTranscriptStore()

    async def sync(now):
        stamp = await run_user_sync(store, {"user_id": USER, "ics_url": "https://calendar.example/basic.ics"}, now=now)
        assert stamp["last_error"] is None
        return [row for row in await store.list_meetings(USER) if row["status"] == "scheduled"]

    (first,) = await sync(before - HOUR)
    assert first["data"]["scheduled_at"] == before.isoformat()
    store._meetings[first["id"]]["status"] = ended["status"]
    store._meetings[first["id"]]["data"]["completion_reason"] = ended["completion_reason"]
    assert await sync(before + timedelta(minutes=5)) == []      # over, and still the calendar's next call
    seen = set()
    for now in (before + 2 * HOUR, _dec(23, "23:59"), _dec(24, "00:00"), _dec(24, "00:01"), after - timedelta(minutes=1)):
        (row,) = await sync(now)
        seen.add((row["id"], row["data"]["scheduled_at"]))
    assert len(seen) == 1 and seen.pop()[1] == after.isoformat()


# ---- the settings -------------------------------------------------------------------------

def _env(begins=None, ends=None) -> dict:
    env = {"VEXA_CALENDAR_LOCAL_TIME_FROM": begins, "VEXA_CALENDAR_LOCAL_TIME_UNTIL": ends}
    return {key: value for key, value in env.items() if value is not None}


def test_the_settings_are_times_with_an_offset():
    noon = _dec(24, "12:00")
    assert local_time_changeover({}) is None
    assert local_time_changeover(_env("", " ")) is None
    assert local_time_changeover(_env(" 2026-12-24T12:00:00Z ")) == (noon, None)
    assert local_time_changeover(_env("2026-12-24T13:00:00+01:00", "2026-12-25T12:00:00Z")) == (noon, noon + DAY)


@pytest.mark.parametrize("env, named", [
    (_env("tomorrow"), "VEXA_CALENDAR_LOCAL_TIME_FROM"),
    (_env("2026-12-24"), "VEXA_CALENDAR_LOCAL_TIME_FROM"),
    (_env("2026-12-24T20:00:00"), "VEXA_CALENDAR_LOCAL_TIME_FROM"),
    (_env("2026-12-24T20:00:00Z", "off"), "VEXA_CALENDAR_LOCAL_TIME_UNTIL"),
    (_env(None, "2026-12-24T20:00:00Z"), "VEXA_CALENDAR_LOCAL_TIME_UNTIL"),
])
def test_anything_else_refuses_the_boot(env, named):
    from vexa_meeting_api.boot.settings import check_calendar_changeover
    from vexa_meeting_api.machinery.infra.declared_settings import ConfigError

    with pytest.raises(ConfigError, match=named):
        check_calendar_changeover(env)


def test_every_replica_writes_its_settings_to_the_log(capsys):
    from vexa_meeting_api.boot.settings import check_calendar_changeover

    assert check_calendar_changeover({}) is None
    assert capsys.readouterr().out == ""
    check_calendar_changeover(_env("2026-12-24T20:00:00Z"))
    check_calendar_changeover(_env("2026-12-24T20:00:00Z", "2026-12-26T00:00:00Z"))
    first, second = capsys.readouterr().out.splitlines()
    assert '"event":"calendar_local_time"' in first and '"until":null' in first
    assert '"from":"2026-12-24T20:00:00+00:00"' in second and '"until":"2026-12-26T00:00:00+00:00"' in second
