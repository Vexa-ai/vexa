"""A start in a room whose earlier bot of the same account is still leaving (``stopping``) is answered 409 with
``Retry-After``, and starts once that bot has left. OFFLINE over the fakes; the Postgres side, where the
unique index holds the room, is tests/postgres/test_room_still_leaving.py."""
from __future__ import annotations

from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo
from vexa_meeting_api.bots.spawn.tests.bots_client import HEADERS, bots_client, spawn_env

BODY = {"platform": "google_meet", "native_meeting_id": "abc-defg-hij"}


def test_a_start_while_the_earlier_bot_leaves_is_told_when_to_retry(monkeypatch):
    spawn_env(monkeypatch)
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    client = bots_client(repo, runtime)
    first = client.post("/bots", headers=HEADERS, json=BODY)
    assert first.status_code == 201, first.text
    repo.set_status(first.json()["id"], "stopping")

    again = client.post("/bots", headers=HEADERS, json=BODY)
    assert again.status_code == 409, again.text
    assert again.headers.get("retry-after") == "10" and "still leaving" in again.text
    assert len(runtime.specs) == 1

    repo.set_status(first.json()["id"], "completed")
    after = client.post("/bots", headers=HEADERS, json=BODY)
    assert after.status_code == 201, after.text
    assert len(runtime.specs) == 2


def test_a_start_beside_a_running_bot_is_not_told_to_retry(monkeypatch):
    spawn_env(monkeypatch)
    client = bots_client()
    assert client.post("/bots", headers=HEADERS, json=BODY).status_code == 201
    again = client.post("/bots", headers=HEADERS, json=BODY)
    assert again.status_code == 409 and "retry-after" not in again.headers


def test_a_queued_start_while_the_earlier_bot_leaves_is_told_when_to_retry():
    """A start over the account's limit waits in the queue; beside a leaving bot it gets the same answer."""
    import asyncio

    import pytest

    from vexa_meeting_api.bots.spawn.errors import RoomStillLeaving

    repo = InMemoryMeetingRepo()
    leaving = repo._table.insert(user_id=7, platform="google_meet", native_meeting_id=BODY["native_meeting_id"],
                                 status="stopping", data={})
    with pytest.raises(RoomStillLeaving):
        asyncio.run(repo.create_meeting_queued(user_id=7, data={}, **BODY))
    repo.set_status(leaving["id"], "completed")
    assert asyncio.run(repo.create_meeting_queued(user_id=7, data={}, **BODY))["status"] == "queued"
