"""A calendar's meeting that the person deleted is not planned again for that date (``meeting/record/deleted_plans.py``).

Drives DELETE /meetings/{id}, the same by the link, and the sync over the in-memory store, OFFLINE."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from vexa_meeting_api.meeting.record import deleted_plans
from vexa_meeting_api.outputs.transcripts import create_app
from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore
from vexa_meeting_api.schedule.calendar_sync import parse_ics, sync_user
from vexa_meeting_api.schedule.calendar_sync.tests.test_sync import USER, _event, _ics

H = {"x-user-id": str(USER)}
NOW = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
AT = NOW + timedelta(days=1)
WORK, FIRST = {"calendar_id": "work", "calendar_name": "Work"}, {"calendar_id": "first", "calendar_name": "First", "legacy": True}


def _at(when: datetime, **more) -> str:
    return _event(start=when.strftime("%Y%m%dT%H%M%SZ"), **more)


async def _sync(store, *events, now=NOW, calendar=WORK):
    return (await sync_user(store, USER, parse_ics(_ics(*events), now=now), **calendar))["counts"]


async def _deleted(store):
    (row,) = await store.list_meetings(USER)
    answer = TestClient(create_app(store, redis=None)).delete(f"/meetings/{row['id']}", headers=H)
    assert answer.status_code == 204, answer.text
    return row


async def _times(store):
    return [row["data"]["scheduled_at"] for row in await store.list_meetings(USER)]


@pytest.mark.parametrize("calendar", [WORK, FIRST, {}], ids=["one of several", "the first feed", "a single feed"])
async def test_a_deleted_meeting_stays_deleted(calendar):
    store = InMemoryTranscriptStore()
    await _sync(store, _at(AT), calendar=calendar)
    await _deleted(store)

    for _ in range(2):
        assert await _sync(store, _at(AT), calendar=calendar) == {"created": 0, "updated": 0, "cancelled": 0}
    assert await store.list_meetings(USER) == []


async def test_one_deleted_from_before_several_calendars_stays_deleted():
    store = InMemoryTranscriptStore()
    await _sync(store, _at(AT), calendar={})
    await _deleted(store)
    assert (await _sync(store, _at(AT), calendar=FIRST))["created"] == 0


async def test_a_deleted_meeting_of_two_calendars_stays_deleted_in_both():
    store, home = InMemoryTranscriptStore(), {"calendar_id": "home", "calendar_name": "Home"}
    await _sync(store, _at(AT))
    await _sync(store, _at(AT), calendar=home)
    await _deleted(store)
    assert [(await _sync(store, _at(AT), calendar=c))["created"] for c in (WORK, home)] == [0, 0]


async def test_the_other_dates_of_a_series_are_planned():
    store, weekly = InMemoryTranscriptStore(), _at(AT, rrule="FREQ=WEEKLY")
    await _sync(store, weekly)
    await _deleted(store)
    assert (await _sync(store, weekly))["created"] == 0
    assert (await _sync(store, weekly, now=NOW + timedelta(days=7)))["created"] == 1
    assert await _times(store) == [(AT + timedelta(days=7)).isoformat()]


async def _deleted_by_link(store, meeting_id=None):
    answer = TestClient(create_app(store, redis=None)).delete(
        "/meetings/google_meet/abc-defg-hij", headers=H, params={"meeting_id": meeting_id} if meeting_id else {})
    assert answer.status_code == 200, answer.text
    return answer.json()["id"]


async def test_a_meeting_deleted_by_its_link_stays_deleted_when_it_is_the_only_one_there():
    store = InMemoryTranscriptStore()
    await _sync(store, _at(AT))
    await _deleted_by_link(store)
    assert (await _sync(store, _at(AT)))["created"] == 0


@pytest.mark.parametrize("named", [False, True], ids=["by the link alone", "named by its id"])
async def test_of_several_meetings_on_a_link_only_a_named_one_stays_deleted(named):
    """The link alone takes the newest: the next date of the series, also when the person means the last call."""
    store, weekly = InMemoryTranscriptStore(), _at(AT, rrule="FREQ=WEEKLY")
    store.seed_meeting(user_id=USER, platform="google_meet", native_meeting_id="abc-defg-hij", status="completed",
                       created_at="2026-01-01T00:00:00Z", data={"scheduled_at": (AT - timedelta(days=7)).isoformat()})
    await _sync(store, weekly)
    (plan,) = [row["id"] for row in await store.list_meetings(USER) if row["status"] == "scheduled"]
    assert await _deleted_by_link(store, plan if named else None) == plan
    assert (await _sync(store, weekly))["created"] == (0 if named else 1)


async def test_an_event_moved_to_another_time_is_planned():
    store = InMemoryTranscriptStore()
    await _sync(store, _at(AT))
    await _deleted(store)
    assert (await _sync(store, _at(AT + timedelta(hours=2))))["created"] == 1


async def test_a_meeting_deleted_at_a_time_the_person_set_is_deleted_at_the_events_own():
    store = InMemoryTranscriptStore()
    await _sync(store, _at(AT))
    (row,) = await store.list_meetings(USER)
    await store.update_planned_meeting(USER, row["id"], {"scheduled_at": (AT + timedelta(hours=3)).isoformat(),
                                                         "scheduled_at_user_set": True})
    assert (await store.list_meetings(USER))[0]["data"]["calendar_scheduled_at"] == AT.isoformat()
    await _deleted(store)
    assert (await _sync(store, _at(AT)))["created"] == 0


async def test_a_plan_made_again_by_hand_stays_the_persons():
    store = InMemoryTranscriptStore()
    await _sync(store, _at(AT))
    await _deleted(store)
    answer = TestClient(create_app(store, redis=None)).post("/meetings", headers=H, json={
        "title": "Mine", "scheduled_at": AT.isoformat(), "meeting_url": "https://meet.google.com/abc-defg-hij"})
    assert answer.status_code == 201, answer.text
    assert await _sync(store, _at(AT)) == {"created": 0, "updated": 0, "cancelled": 0}
    (row,) = await store.list_meetings(USER)
    assert row["data"]["title"] == "Mine" and row["data"]["auto_join"] is True


async def test_what_the_sync_itself_retires_is_planned_when_it_is_back():
    store = InMemoryTranscriptStore()
    await _sync(store, _at(AT))
    assert (await _sync(store))["cancelled"] == 1
    assert (await _sync(store, _at(AT)))["created"] == 1


def test_a_note_ends_soon_after_its_date_and_names_nothing_of_the_event():
    uid = "standup@example.com"
    data = {"calendar_sources": [{"id": "work", "uid": uid}], "calendar_uid": uid, "scheduled_at": AT.isoformat()}
    ((key, at, seconds),) = deleted_plans.notes(USER, data, now=NOW)
    assert uid not in key and at == AT.isoformat()
    assert seconds == (timedelta(days=1) + deleted_plans.KEPT_AFTER).total_seconds()
    assert deleted_plans.notes(USER, data, now=AT + timedelta(hours=2)) == []
    assert deleted_plans.notes(USER, {"scheduled_at": AT.isoformat()}, now=NOW) == []
