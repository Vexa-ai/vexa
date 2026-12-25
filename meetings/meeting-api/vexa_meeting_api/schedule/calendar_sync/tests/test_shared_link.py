"""Two calendar events on ONE meeting link (#1726): one holds the link, neither goes missing.

Drives the shipped parse_ics/sync_user over the in-memory store, offline.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from vexa_meeting_api.bots.spawn.auto_join.sweep import due_rows
from vexa_meeting_api.schedule.calendar_sync import parse_ics, sync_user
from vexa_meeting_api.schedule.calendar_sync.sync import LINK_IN_USE
from vexa_meeting_api.outputs.transcripts import create_app
from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore
from vexa_meeting_api.events.webhooks import clean_meeting_data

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
    assert "auto_join_waiting" not in rows["Daily Check"]["data"]
    assert rows["PRODUCT"]["native_meeting_id"] is None
    assert rows["PRODUCT"]["data"]["auto_join_waiting"] == LINK_IN_USE
    assert "auto_join_error" not in rows["PRODUCT"]["data"]      # waiting is not a failure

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
    assert "auto_join_waiting" not in rows["PRODUCT"]["data"]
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


async def test_a_plan_without_a_time_becomes_the_event_and_waits_like_it():
    store = InMemoryTranscriptStore()
    by_hand = await store.create_planned_meeting(
        USER, platform="google_meet", native_meeting_id=ROOM, title="By hand")
    await _sync(store, PRODUCT)
    assert store._meetings[by_hand["id"]]["native_meeting_id"] == ROOM
    for _ in range(2):
        await _sync(store, PRODUCT, DAILY)
        assert (await _rows(store))["Daily Check"]["native_meeting_id"] == ROOM
        assert store._meetings[by_hand["id"]]["data"]["auto_join_waiting"]["code"] == LINK_IN_USE["code"]
    await _sync(store, PRODUCT)
    await _sync(store, PRODUCT)
    assert store._meetings[by_hand["id"]]["native_meeting_id"] == ROOM


async def _by_hand(store, at):
    row = await store.create_planned_meeting(
        USER, platform="google_meet", native_meeting_id=ROOM, title="By hand", scheduled_at=at, auto_join=True)
    return row["id"]


BEFORE, AFTER = "2026-09-23T15:00:00+00:00", "2026-09-30T15:00:00+00:00"      # of PRODUCT's 24 September


@pytest.mark.parametrize("calendar", ["work", None])
async def test_a_plan_by_hand_before_the_event_keeps_the_link(calendar):
    store = InMemoryTranscriptStore()
    plan = await _by_hand(store, BEFORE)
    await _sync(store, PRODUCT, calendar=calendar)
    rows = await _rows(store)
    assert (rows["By hand"]["id"], rows["By hand"]["native_meeting_id"]) == (plan, ROOM)
    assert rows["By hand"]["data"]["scheduled_at"] == BEFORE
    assert "calendar_uid" not in rows["By hand"]["data"]
    assert [r["id"] for r in due_rows(list(rows.values()), now=datetime.fromisoformat(BEFORE))] == [plan]
    assert rows["PRODUCT"]["native_meeting_id"] is None
    assert rows["PRODUCT"]["data"]["auto_join_waiting"] == LINK_IN_USE

    again = await _sync(store, PRODUCT, calendar=calendar)
    assert again["counts"] == {"created": 0, "updated": 0, "cancelled": 0}


@pytest.mark.parametrize("known_before", [True, False])
@pytest.mark.parametrize("calendar", ["work", None])
async def test_a_bot_goes_to_the_event_and_then_to_the_plan_by_hand_after_it(calendar, known_before):
    store, url = InMemoryTranscriptStore(), f"https://meet.google.com/{ROOM}?authuser=0"
    if known_before:
        await _sync(store, PRODUCT, calendar=calendar)
    held = {"id": (await _rows(store))["PRODUCT"]["id"]} if known_before else None
    if held:            # the link is free while the plan is made
        await store.update_planned_meeting(USER, held["id"], {"platform": "unknown", "native_meeting_id": None})
    plan = (await store.create_planned_meeting(USER, platform="google_meet", native_meeting_id=ROOM, title="By hand",
                                               scheduled_at=AFTER, meeting_url=url, auto_join=True))["id"]
    await _sync(store, PRODUCT, calendar=calendar)
    again = await _sync(store, PRODUCT, calendar=calendar)
    assert again["counts"] == {"created": 0, "updated": 0, "cancelled": 0}
    rows = await _rows(store)
    event = rows["PRODUCT"]
    assert [r["id"] for r in due_rows(list(rows.values()), now=datetime(2026, 9, 24, 14, 0, tzinfo=timezone.utc))
            ] == [event["id"]]
    waiting = rows["By hand"]
    assert waiting["native_meeting_id"] is None and waiting["data"]["scheduled_at"] == AFTER
    assert waiting["data"]["auto_join_waiting"]["code"] == LINK_IN_USE["code"]

    store._meetings[event["id"]].update(status="completed")
    store._meetings[event["id"]]["data"]["completion_reason"] = "normal_completion"
    for minutes in (0, 5):       # the series' next call, 1 October, comes after the plan
        await _sync(store, PRODUCT, calendar=calendar,
                    now=datetime(2026, 9, 24, 15, 30, tzinfo=timezone.utc) + timedelta(minutes=minutes))
    row = (await _rows(store))["By hand"]
    assert (row["id"], row["platform"], row["native_meeting_id"]) == (plan, "google_meet", ROOM)
    assert row["data"]["constructed_meeting_url"] == url and "auto_join_waiting" not in row["data"]
    assert [r["id"] for r in due_rows(list((await _rows(store)).values()), now=datetime.fromisoformat(AFTER))] == [plan]


async def test_the_plan_goes_before_the_next_call_of_a_daily_series():
    """Today's daily is over and its row moved to tomorrow, still with the link. The plan is for today."""
    store = InMemoryTranscriptStore()
    plan = await _by_hand(store, BEFORE)
    await _sync(store, DAILY)
    assert (await _rows(store))["Daily Check"]["native_meeting_id"] == ROOM
    for _ in range(2):
        out = await _sync(store, DAILY, now=datetime(2026, 9, 23, 10, 0, tzinfo=timezone.utc))
    assert out["counts"] == {"created": 0, "updated": 0, "cancelled": 0}
    rows = await _rows(store)
    assert (rows["By hand"]["id"], rows["By hand"]["native_meeting_id"]) == (plan, ROOM)
    assert rows["Daily Check"]["data"]["scheduled_at"] == "2026-09-24T09:00:00+00:00"
    assert rows["Daily Check"]["data"]["auto_join_waiting"] == LINK_IN_USE


async def test_a_calendar_taken_away_gives_the_link_back():
    store = InMemoryTranscriptStore()
    plan = await _by_hand(store, AFTER)
    await _sync(store, PRODUCT)
    await sync_user(store, USER, {"events": [], "cancelled_uids": []}, calendar_id="work", calendar_name="work")
    assert store._meetings[plan]["native_meeting_id"] == ROOM


async def test_the_link_of_a_meeting_in_progress_is_not_taken():
    store = InMemoryTranscriptStore()
    plan = await _by_hand(store, AFTER)
    await _sync(store, PRODUCT)
    store._meetings[(await _rows(store))["PRODUCT"]["id"]]["status"] = "active"
    await _sync(store, PRODUCT, now=datetime(2026, 9, 24, 14, 30, tzinfo=timezone.utc))
    assert store._meetings[plan]["native_meeting_id"] is None


async def test_an_event_without_a_bot_takes_no_link_from_a_plan_by_hand():
    store = InMemoryTranscriptStore()
    plan = await _by_hand(store, AFTER)
    await _sync(store, PRODUCT, auto_join_default=False)
    assert store._meetings[plan]["native_meeting_id"] == ROOM


@pytest.mark.parametrize("patch, link", [
    ({"platform": "unknown", "native_meeting_id": None}, None),
    ({"platform": "google_meet", "native_meeting_id": "abc-defg-hij"}, "abc-defg-hij")], ids=["taken off", "changed"])
async def test_a_link_the_user_changes_while_waiting_is_not_undone(patch, link):
    store = InMemoryTranscriptStore()
    plan = await _by_hand(store, AFTER)
    await _sync(store, PRODUCT)
    await store.update_planned_meeting(USER, plan, patch)
    await _sync(store)                                    # the event is gone from the calendar
    await _sync(store)
    assert store._meetings[plan]["native_meeting_id"] == link


async def test_an_event_that_joined_a_plan_and_moves_to_another_link_keeps_the_new_one():
    store, other = InMemoryTranscriptStore(), "abc-defg-hij"
    plan = await _by_hand(store, "2026-09-24T14:00:00+00:00")
    await _sync(store, PRODUCT, DAILY)
    assert len(await store.list_meetings(USER)) == 2          # the plan is PRODUCT's, though the daily call has the link
    assert store._meetings[plan]["data"]["calendar_uid"] == "product"
    await _sync(store, PRODUCT, DAILY)
    assert store._meetings[plan]["native_meeting_id"] is None
    daily_there = _event("d2", "Other daily", "20260922T080000Z", "FREQ=DAILY", room=other)
    for _ in range(2):           # both links are held by a daily call
        await _sync(store, _event("product", "PRODUCT", "20260924T140000Z", room=other), DAILY, daily_there)
    assert store._meetings[plan]["native_meeting_id"] is None
    for _ in range(2):           # the first link is free again, and is not this meeting's any more
        await _sync(store, _event("product", "PRODUCT", "20260924T140000Z", room=other), daily_there)
    assert store._meetings[plan]["native_meeting_id"] is None


@pytest.mark.parametrize("minutes, adopted", [(-5, True), (0, True), (5, True), (6, False)])
async def test_a_meeting_planned_by_hand_for_the_events_time_is_the_event(minutes, adopted):
    store, start = InMemoryTranscriptStore(), datetime(2026, 9, 24, 14, 0, tzinfo=timezone.utc)
    plan = await _by_hand(store, (start + timedelta(minutes=minutes)).isoformat())
    await _sync(store, PRODUCT)
    assert len(await _rows(store)) == (1 if adopted else 2)
    assert (store._meetings[plan]["data"].get("calendar_uid") == "product") is adopted


@pytest.mark.parametrize("known_before", [True, False])
async def test_a_plan_by_hand_whose_time_is_over_gives_the_link_up(known_before):
    """No bot went to it, so it is still planned. It does not keep the link from the calendar for good."""
    store = InMemoryTranscriptStore()
    plan = await _by_hand(store, "2026-09-23T09:00:00+00:00")
    if known_before:
        await _sync(store, PRODUCT)
        assert (await _rows(store))["PRODUCT"]["native_meeting_id"] is None
    await _sync(store, PRODUCT, now=datetime(2026, 9, 23, 9, 16, tzinfo=timezone.utc))
    rows = await _rows(store)
    assert rows["PRODUCT"]["native_meeting_id"] == ROOM
    assert "auto_join_waiting" not in rows["PRODUCT"]["data"]
    assert rows["By hand"]["id"] == plan and rows["By hand"]["native_meeting_id"] is None
    assert rows["By hand"]["data"]["scheduled_at"] == "2026-09-23T09:00:00+00:00"
    assert "auto_join_waiting" not in rows["By hand"]["data"]


async def test_a_row_given_a_link_or_whose_event_lost_its_own_no_longer_waits():
    store = InMemoryTranscriptStore()
    await _sync(store, PRODUCT, DAILY)
    waiting = (await _rows(store))["PRODUCT"]["id"]
    await _sync(store, DAILY, PRODUCT.replace(f"LOCATION:https://meet.google.com/{ROOM}\r\n", ""))
    assert "auto_join_waiting" not in store._meetings[waiting]["data"]
    await _sync(store, PRODUCT, DAILY)
    assert store._meetings[waiting]["data"]["auto_join_waiting"] == LINK_IN_USE
    await store.update_planned_meeting(USER, waiting, {
        "platform": "google_meet", "native_meeting_id": "by-hand-abc"})
    assert "auto_join_waiting" not in store._meetings[waiting]["data"]


@pytest.mark.parametrize("private_first", [True, False])
async def test_no_reader_learns_which_event_holds_the_link(private_first):
    """The waiting row may be shared with people who may not see the event that holds its link."""
    private = _event("p", "Exit talk with Ada",
                     "20260924T031700Z" if private_first else "20260925T031700Z")
    team = _event("t", "Team weekly", "20260924T140000Z")
    store = InMemoryTranscriptStore()
    await _sync(store, team)                       # the team's event has the link first in both cases
    row = (await _rows(store))["Team weekly"]["id"]
    if not private_first:
        await store.update_planned_meeting(USER, row, {"auto_join": False, "auto_join_user_set": True})
    await _sync(store, private, team)
    assert store._meetings[row]["data"]["auto_join_waiting"] == LINK_IN_USE
    await store.update_planned_meeting(USER, row, {"workspace_id": "ws_team"})

    client = TestClient(create_app(store, redis=None))
    member = {"x-user-id": "8", "x-user-workspaces": "ws_team"}
    owner = {"x-user-id": str(USER)}
    link = client.post(f"/meetings/{row}/share", headers=owner, json={"mode": "open"})
    accepted = client.post("/transcripts/share/accept", headers={"x-user-id": "9"},
                           json={"token": link.json()["token"]})
    assert accepted.status_code == 200, accepted.text
    seen = {}
    for who, headers in {"member": member, "share": {"x-user-id": "9"}}.items():
        for path in ("/meetings", f"/meetings/{row}", f"/transcripts/by-id/{row}"):
            seen[who, path] = client.get(path, headers=headers)
    assert client.get("/meetings", headers=member).json()["meetings"][0]["id"] == row
    seen["webhook", ""] = json.dumps(clean_meeting_data(store._meetings[row]["data"]))
    for where, answer in seen.items():
        body = answer if isinstance(answer, str) else answer.text
        assert isinstance(answer, str) or answer.status_code == 200, (where, body)
        assert "Team weekly" in body, where
        for told in ("Exit talk", "Ada", "03:17", "2026-09-25"):
            assert told not in body, where


async def test_a_finished_occurrence_takes_no_link_from_another_event():
    store = InMemoryTranscriptStore()
    store.seed_meeting(user_id=USER, platform="google_meet", native_meeting_id=ROOM, status="completed",
                       data={"calendar_uid": "daily", "title": "Daily Check",
                             "calendar_sources": [{"id": "work", "uid": "daily"}],
                             "scheduled_at": "2026-09-23T09:00:00+00:00", "auto_join": True})
    await _sync(store, PRODUCT)
    for _ in range(2):
        await _sync(store, DAILY, PRODUCT)
        rows = await _rows(store)
        assert set(rows) == {"PRODUCT"}      # today's daily is over, tomorrow's comes with a later sync
        assert rows["PRODUCT"]["native_meeting_id"] == ROOM
        assert rows["PRODUCT"]["data"]["scheduled_at"] == "2026-09-24T14:00:00+00:00"


async def test_the_plan_kept_for_a_later_date_gives_the_link_to_a_meeting_before_it():
    """The weekly call of today is over and its plan is for next week. Its place in line is next week's."""
    store = InMemoryTranscriptStore()
    weekly = {"calendar_uid": "weekly", "title": "Weekly", "auto_join": True, "calendar_managed": True,
              "calendar_sources": [{"id": "work", "uid": "weekly", "auto_join": True}]}
    store.seed_meeting(user_id=USER, platform="google_meet", native_meeting_id=ROOM, status="completed",
                       data={**weekly, "scheduled_at": "2026-09-23T09:00:00+00:00"})
    store.seed_meeting(user_id=USER, platform="google_meet", native_meeting_id=ROOM, status="scheduled",
                       data={**weekly, "scheduled_at": "2026-09-30T09:00:00+00:00"})
    await _sync(store, _event("weekly", "Weekly", "20260923T090000Z", "FREQ=WEEKLY"), PRODUCT)
    rows = await _rows(store)
    assert rows["PRODUCT"]["native_meeting_id"] == ROOM
    assert rows["Weekly"]["native_meeting_id"] is None
    assert rows["Weekly"]["data"]["scheduled_at"] == "2026-09-30T09:00:00+00:00"
    assert rows["Weekly"]["data"]["auto_join_waiting"] == LINK_IN_USE
