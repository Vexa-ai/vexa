"""A meeting follows its newest bot only: a late report of the run before (a continued meeting, a plan claimed after
PUT …/intent, a Meet respawn) is acknowledged and not applied. Over the shipped callback with in-process fakes."""
from __future__ import annotations

import asyncio

from fastapi.testclient import TestClient

from vexa_meeting_api import create_app
from vexa_meeting_api.bots.spawn.fakes import InMemoryMeetingRepo

ENDPOINT = "/bots/internal/callback/lifecycle"


def _two_runs():
    repo = InMemoryMeetingRepo()
    m = asyncio.run(repo.create_meeting(user_id=1, platform="google_meet", native_meeting_id="m1",
                                        data={"bot_hot": {"fingerprint": "f"}}))
    asyncio.run(repo.create_session(meeting_id=m["id"], session_uid="old"))
    asyncio.run(repo.create_session(meeting_id=m["id"], session_uid="new"))   # the next launch on the same row
    repo.set_status(m["id"], "requested")
    return repo, m["id"], TestClient(create_app(open_callbacks=True, meeting_repo=repo))


def test_a_late_report_of_the_run_before_is_not_applied(goldens):
    repo, mid, client = _two_runs()
    for case in ("joining", "active", "completed-stopped"):
        r = client.post(ENDPOINT, json={**goldens[case], "connection_id": "old"})
        assert r.status_code == 200 and r.json()["status"] == "ignored", r.text
    row = repo._meetings[mid]
    assert row["status"] == "requested" and "bot_hot_ran" not in row["data"] and "status_transition" not in row["data"]


def test_the_newest_run_reports_as_before(goldens):
    repo, mid, client = _two_runs()
    for case in ("joining", "active"):
        r = client.post(ENDPOINT, json={**goldens[case], "connection_id": "new"})
        assert r.status_code == 200 and r.json()["status"] == "accepted", r.text
    row = repo._meetings[mid]
    assert row["status"] == "active" and [t["to"] for t in row["data"]["status_transition"]] == ["joining", "active"]


def test_a_session_no_meeting_has_and_a_failed_read_apply_as_before(goldens):
    assert asyncio.run(InMemoryMeetingRepo().is_newest_session(session_uid="nobody")) is None

    class Down(InMemoryMeetingRepo):
        async def is_newest_session(self, *, session_uid):
            raise ConnectionError("database down")

    repo = Down()
    m = asyncio.run(repo.create_meeting(user_id=1, platform="google_meet", native_meeting_id="m1", data={}))
    asyncio.run(repo.create_session(meeting_id=m["id"], session_uid="only"))
    repo.set_status(m["id"], "requested")
    r = TestClient(create_app(open_callbacks=True, meeting_repo=repo)).post(
        ENDPOINT, json={**goldens["joining"], "connection_id": "only"})
    assert r.status_code == 200 and r.json()["status"] == "accepted", r.text


def test_the_first_audio_on_a_repeated_active_is_written_only_with_the_setting(goldens, monkeypatch):
    """A hot bot sends its report again when audio first flows: with VEXA_BOT_HOT_AUDIO_WITHIN_S set only that report
    is written, the trail stays as it was; unset, the repeated `active` is the no-op it always was."""
    from vexa_meeting_api.bots.hot import autostop

    report = {"settings": {}, "problems": [], "capture": {"source": "bundle", "version": "c2"}, "audio_signal": True}
    for live, kept in ((None, False), (120_000, True)):
        monkeypatch.setattr(autostop, "AUDIO_LIVE_MS", live)
        repo, mid, client = _two_runs()
        for case in ("joining", "active"):
            r = client.post(ENDPOINT, json={**goldens[case], "connection_id": "new", "bot_hot": {**report, "no_audio_ms": 0}})
            assert r.status_code == 200, r.text
        trail = list(repo._meetings[mid]["data"]["status_transition"])
        r = client.post(ENDPOINT, json={**goldens["active"], "connection_id": "new", "bot_hot": {**report, "audio_ms": 1_500}})
        assert r.status_code == 200, r.text
        row = repo._meetings[mid]
        assert row["status"] == "active" and row["data"]["status_transition"] == trail
        assert (row["data"]["bot_hot_ran"].get("audio_ms") == 1_500) is kept
        if kept:
            assert row["data"]["bot_hot_ran"]["joined"] is True
