"""Two calendar events on ONE meeting link (#1726): one holds the link, neither goes missing.

Drives the shipped parse_ics/sync_user over the in-memory store, offline.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from meeting_api.bot_spawn.auto_join import due_rows
from meeting_api.calendar_sync import parse_ics, sync_user
from meeting_api.collector.fakes import InMemoryTranscriptStore

USER = 7
NOW = datetime(2026, 9, 23, 6, 0, tzinfo=timezone.utc)
ROOM = "aaa-bbbb-ccc"


def _event(uid, title, start, rrule=None, room=ROOM):
    return (f"BEGIN:VEVENT\r\nUID:{uid}\r\nDTSTAMP:20260901T000000Z\r\nDTSTART:{start}\r\nSUMMARY:{title}\r\n"
            f"LOCATION:https://meet.google.com/{room}\r\n" + (f"RRULE:{rrule}\r\n" if rrule else "")
            + "END:VEVENT\r\n")


PRODUCT = _event("product", "PRODUCT", "20260924T140000Z", "FREQ=WEEKLY")
DAILY = _event("daily", "Daily Check", "20260922T090000Z", "FREQ=DAILY")


async def _sync(store, *events, now=NOW, calendar="work", **kw):
    text = "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//t//EN\r\n" + "".join(events) + "END:VCALENDAR\r\n"
    ids = {"calendar_id": calendar, "calendar_name": calendar} if calendar else {}
    return await sync_user(store, USER, parse_ics(text, now=now), **ids, **kw)


async def _rows(store):
    return {row["data"]["title"]: row for row in await store.list_meetings(USER)
            if row["status"] in ("idle", "scheduled")}


@pytest.mark.parametrize("calendar", ["work", None])
@pytest.mark.parametrize("feed", [(PRODUCT, DAILY), (DAILY, PRODUCT)])
async def test_both_events_are_listed_and_the_next_one_holds_the_link(calendar, feed):
    store = InMemoryTranscriptStore()
    await _sync(store, *feed, calendar=calendar)
    rows = await _rows(store)
    assert set(rows) == {"PRODUCT", "Daily Check"}
    assert rows["Daily Check"]["native_meeting_id"] == ROOM
    assert "auto_join_error" not in rows["Daily Check"]["data"]
    assert rows["PRODUCT"]["native_meeting_id"] is None
    assert '"Daily Check" (2026-09-23 09:00 UTC)' in rows["PRODUCT"]["data"]["auto_join_error"]

    again = await _sync(store, *feed, calendar=calendar)
    assert again["counts"] == {"created": 0, "updated": 0, "cancelled": 0}


async def test_an_earlier_event_added_later_takes_the_link_over():
    store = InMemoryTranscriptStore()
    await _sync(store, PRODUCT)
    assert (await _rows(store))["PRODUCT"]["native_meeting_id"] == ROOM
    await _sync(store, PRODUCT, DAILY)
    rows = await _rows(store)
    assert rows["Daily Check"]["native_meeting_id"] == ROOM
    assert rows["PRODUCT"]["native_meeting_id"] is None
    assert "constructed_meeting_url" not in rows["PRODUCT"]["data"]


async def test_the_link_moves_on_when_its_holder_is_over():
    store = InMemoryTranscriptStore()
    await _sync(store, PRODUCT, DAILY)
    for day in (23, 24):
        held = (await _rows(store))["Daily Check"]
        store._meetings[held["id"]].update(status="completed")
        store._meetings[held["id"]]["data"]["completion_reason"] = "normal_completion"
        after = datetime(2026, 9, day, 9, 10, tzinfo=timezone.utc)
        await _sync(store, PRODUCT, DAILY, now=after)
        await _sync(store, PRODUCT, DAILY, now=after + timedelta(minutes=20))
    rows = await _rows(store)
    assert rows["PRODUCT"]["native_meeting_id"] == ROOM
    assert "auto_join_error" not in rows["PRODUCT"]["data"]
    assert rows["Daily Check"]["native_meeting_id"] is None
    at = datetime(2026, 9, 24, 14, 0, tzinfo=timezone.utc)
    assert [r["id"] for r in due_rows(list(rows.values()), now=at)] == [rows["PRODUCT"]["id"]]


async def test_a_live_meeting_keeps_its_own_event():
    store = InMemoryTranscriptStore()
    await _sync(store, DAILY)
    live = (await _rows(store))["Daily Check"]["id"]
    store._meetings[live]["status"] = "active"
    await _sync(store, PRODUCT, DAILY)
    assert store._meetings[live]["data"]["calendar_uid"] == "daily"
    assert store._meetings[live]["native_meeting_id"] == ROOM
    assert (await _rows(store))["PRODUCT"]["native_meeting_id"] is None


async def test_an_event_the_user_disarmed_gives_the_link_to_an_armed_one():
    store = InMemoryTranscriptStore()
    await _sync(store, DAILY)
    daily = (await _rows(store))["Daily Check"]["id"]
    await store.update_planned_meeting(USER, daily, {"auto_join": False, "auto_join_user_set": True})
    for _ in range(2):
        await _sync(store, DAILY, PRODUCT)
        rows = await _rows(store)
        assert rows["PRODUCT"]["native_meeting_id"] == ROOM
        assert rows["Daily Check"]["native_meeting_id"] is None


async def test_an_event_moved_onto_a_held_link_loses_its_old_one():
    store = InMemoryTranscriptStore()
    await _sync(store, DAILY, _event("product", "PRODUCT", "20260924T140000Z", room="abc-defg-hij"))
    assert (await _rows(store))["PRODUCT"]["native_meeting_id"] == "abc-defg-hij"
    await _sync(store, DAILY, _event("product", "PRODUCT", "20260924T150000Z"))
    row = (await _rows(store))["PRODUCT"]
    assert row["native_meeting_id"] is None
    assert row["data"]["scheduled_at"] == "2026-09-24T15:00:00+00:00"


async def test_one_meeting_under_two_uids_in_two_calendars_stays_one_row():
    store = InMemoryTranscriptStore()
    await _sync(store, _event("a", "Sync", "20260923T090000Z"), calendar="work")
    await _sync(store, _event("b", "Sync", "20260923T090000Z"), calendar="home")
    (row,) = await store.list_meetings(USER)
    assert [s["uid"] for s in row["data"]["calendar_sources"]] == ["a", "b"]


async def test_a_meeting_planned_by_hand_keeps_its_link():
    store = InMemoryTranscriptStore()
    by_hand = await store.create_planned_meeting(
        USER, platform="google_meet", native_meeting_id=ROOM, title="By hand")
    await _sync(store, PRODUCT)
    await _sync(store, PRODUCT, DAILY)
    assert store._meetings[by_hand["id"]]["native_meeting_id"] == ROOM
    rows = await _rows(store)
    assert rows["Daily Check"]["native_meeting_id"] is None
