"""A planned meeting's time is one the auto-join sweep can read, or it is refused.

POST /meetings, PATCH /meetings/{id} and PUT .../intent take a time. One that is not ISO-8601 is
answered 422; one with an offset is stored as the same instant in UTC, and the sweep finds it due.

Drives the collector ``create_app`` over the in-memory fake, OFFLINE (TestClient, no docker/DB).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from vexa_meeting_api.bots.spawn.auto_join.sweep import due_rows
from vexa_meeting_api.outputs.transcripts import create_app
from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore

USER = 7
H = {"x-user-id": str(USER)}
URL = "https://meet.google.com/abc-defg-hij"
PLAT, NID = "google_meet", "abc-defg-hij"
UNREADABLE = "2026-12-25 10:00 CET"


class _Redis:
    async def publish(self, channel, data):
        pass


def _client():
    store = InMemoryTranscriptStore()
    return TestClient(create_app(store, redis=_Redis())), store


def test_post_refuses_a_time_that_is_not_iso8601():
    client, store = _client()
    r = client.post("/meetings", json={"scheduled_at": UNREADABLE, "meeting_url": URL}, headers=H)
    assert r.status_code == 422, r.text
    assert not store._meetings


def test_patch_refuses_a_time_that_is_not_iso8601():
    client, store = _client()
    mid = client.post("/meetings", json={"title": "t"}, headers=H).json()["id"]
    r = client.patch(f"/meetings/{mid}", json={"scheduled_at": UNREADABLE}, headers=H)
    assert r.status_code == 422, r.text
    assert "scheduled_at" not in store._meetings[mid]["data"]


def test_intent_refuses_a_time_that_is_not_iso8601():
    client, store = _client()
    mid = store.seed_meeting(user_id=USER, platform=PLAT, native_meeting_id=NID, status="idle")
    r = client.put(f"/meetings/{PLAT}/{NID}/intent", json={"intent": "scheduled", "at": UNREADABLE}, headers=H)
    assert r.status_code == 422, r.text
    assert store._meetings[mid]["status"] == "idle"


def test_a_time_with_an_offset_is_stored_in_utc_and_the_sweep_finds_it():
    client, store = _client()
    now = datetime.now(timezone.utc).replace(microsecond=0)
    local = (now + timedelta(seconds=30)).astimezone(timezone(timedelta(hours=1))).isoformat()
    r = client.post("/meetings", json={"scheduled_at": local, "meeting_url": URL}, headers=H)
    assert r.status_code == 201, r.text
    mid = r.json()["id"]
    stored = store._meetings[mid]["data"]["scheduled_at"]
    assert stored == (now + timedelta(seconds=30)).isoformat().replace("+00:00", "Z")
    assert due_rows([store._meetings[mid]], now=now) == [store._meetings[mid]]


@pytest.mark.parametrize("at", ["2099-07-10T15:00:00Z", "2099-07-10T15:00:00.000Z", "2099-07-10T15:00:00+00:00"])
def test_a_time_sent_in_utc_is_read_back_as_it_was_written(at):
    client, store = _client()
    r = client.post("/meetings", json={"scheduled_at": at, "meeting_url": URL}, headers=H)
    assert r.status_code == 201, r.text
    row = store._meetings[r.json()["id"]]
    assert row["data"]["scheduled_at"] == at
    assert due_rows([row], now=datetime(2099, 7, 10, 15, tzinfo=timezone.utc)) == [row]


def test_an_empty_time_still_means_no_time():
    client, store = _client()
    r = client.post("/meetings", json={"title": "t", "scheduled_at": ""}, headers=H)
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "idle"


def test_going_idle_ignores_an_unreadable_time():
    client, store = _client()
    mid = store.seed_meeting(user_id=USER, platform=PLAT, native_meeting_id=NID, status="scheduled")
    r = client.put(f"/meetings/{PLAT}/{NID}/intent", json={"intent": "idle", "at": UNREADABLE}, headers=H)
    assert r.status_code == 200, r.text
    assert store._meetings[mid]["status"] == "idle"
