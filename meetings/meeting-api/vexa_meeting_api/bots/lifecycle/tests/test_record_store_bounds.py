"""A process keeps the lifecycle record of a session only while it may still need it: the record of an ended session
is dropped, and past a bound the least recently used one is, to be made again from the meeting row."""
from __future__ import annotations

import asyncio
import json

from fastapi.testclient import TestClient

from vexa_meeting_api import create_app
from vexa_meeting_api.bots.lifecycle.record import MeetingStore
from vexa_meeting_api.bots.spawn.fakes import InMemoryMeetingRepo

ENDPOINT = "/bots/internal/callback/lifecycle"


def _meeting(repo: InMemoryMeetingRepo, session: str, native: str) -> int:
    mid = asyncio.run(repo.create_meeting(user_id=1, platform="google_meet", native_meeting_id=native, data={}))["id"]
    asyncio.run(repo.create_session(meeting_id=mid, session_uid=session))
    return mid


def _report(door: TestClient, session: str, status: str, **fields):
    return door.post(ENDPOINT, json={"connection_id": session, "status": status, **fields})


def test_the_record_of_an_ended_session_is_dropped_and_a_repeat_of_the_end_sends_nothing_again():
    repo = InMemoryMeetingRepo()
    mid = _meeting(repo, "s", "m1")
    app = create_app(open_callbacks=True, meeting_repo=repo)
    door = TestClient(app)
    for status in ("joining", "active"):
        assert _report(door, "s", status).status_code == 200
    assert app.state.lifecycle_store.get("s") is not None

    assert _report(door, "s", "completed", completion_reason="stopped").status_code == 200
    assert app.state.lifecycle_store.get("s") is None
    assert len(app.state.lifecycle_store) == 0
    sent = len(app.state.status_change_webhooks)

    assert _report(door, "s", "completed", completion_reason="stopped").status_code == 200
    assert len(app.state.status_change_webhooks) == sent
    assert repo._meetings[mid]["status"] == "completed"
    assert [e["to"] for e in repo._meetings[mid]["data"]["status_transition"]] == ["joining", "active", "completed"]


def test_an_end_whose_write_failed_is_written_when_the_bot_sends_it_again():
    repo = InMemoryMeetingRepo()
    mid = _meeting(repo, "s", "m1")
    write = repo.update_meeting_status
    failed: list[str] = []

    async def failing_end_once(**kw):
        if kw.get("status") == "completed" and not failed:
            failed.append(kw["status"])
            raise RuntimeError("database gone")
        return await write(**kw)

    repo.update_meeting_status = failing_end_once
    app = create_app(open_callbacks=True, meeting_repo=repo)
    door = TestClient(app)
    for status in ("joining", "active"):
        assert _report(door, "s", status).status_code == 200
    assert _report(door, "s", "completed", completion_reason="stopped").status_code == 200
    assert failed and repo._meetings[mid]["status"] == "active"

    assert _report(door, "s", "completed", completion_reason="stopped").status_code == 200
    assert repo._meetings[mid]["status"] == "completed"
    assert [e["to"] for e in repo._meetings[mid]["data"]["status_transition"]] == ["joining", "active", "completed"]


def test_past_its_bound_the_store_drops_the_least_recently_used_record_and_says_so(capsys):
    store = MeetingStore(max_records=2)
    store.get_or_create("a")
    store.get_or_create("b")
    store.get("a")
    capsys.readouterr()
    store.get_or_create("c")
    assert len(store) == 2
    assert store.get("b") is None
    assert store.get("a") is not None and store.get("c") is not None
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    dropped = [line for line in lines if line.get("event") == "lifecycle_record_dropped"]
    assert len(dropped) == 1 and dropped[0]["level"] == "warning" and dropped[0]["fields"]["records"] == 2


def test_a_dropped_record_is_made_again_from_the_row_when_its_session_reports():
    repo = InMemoryMeetingRepo()
    first = _meeting(repo, "s1", "m1")
    _meeting(repo, "s2", "m2")
    app = create_app(open_callbacks=True, meeting_repo=repo, meeting_store=MeetingStore(max_records=1))
    door = TestClient(app)
    for status in ("joining", "active"):
        assert _report(door, "s1", status).status_code == 200
    assert _report(door, "s2", "joining").status_code == 200
    assert app.state.lifecycle_store.get("s1") is None

    assert _report(door, "s1", "completed", completion_reason="stopped").status_code == 200
    assert repo._meetings[first]["status"] == "completed"
    assert [e["to"] for e in repo._meetings[first]["data"]["status_transition"]] == ["joining", "active",
                                                                                     "completed"]
