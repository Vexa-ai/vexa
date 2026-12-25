"""``VEXA_RETRY_UNASKED_STOP``: a ``stopped`` nobody asked for, before admission, is a failure to join.

Driven through the callback route: the bot reports its own ``stopped`` / ``user_action`` verdict,
because it cannot tell a termination signal from its user's stop. The row can (``stop_requested``).
"""
from __future__ import annotations

import asyncio

import httpx
import pytest

from vexa_meeting_api import create_app
from vexa_meeting_api.bots.spawn.fakes import InMemoryMeetingRepo
from vexa_meeting_api.bots.lifecycle.occurrence import Disposition, disposition

LIFECYCLE = "/bots/internal/callback/lifecycle"
TIMINGS = {"time_to_lobby_ms": 19000, "time_in_lobby_ms": 41000, "total_ms": 60000}
WALK = {"joining": ("joining",), "awaiting_admission": ("joining", "awaiting_admission"),
        "needs_help": ("joining", "awaiting_admission", "needs_help"), "active": ("joining", "active")}


def _ends_after(walk: str, *, stop_requested: bool, reason: str = "stopped while awaiting admission") -> dict:
    """The bot reports the statuses of ``walk``, then its own ``stopped`` terminal."""
    async def scenario():
        repo = InMemoryMeetingRepo()
        m = await repo.create_meeting(user_id=1, platform="google_meet", native_meeting_id="m1", data={})
        await repo.create_session(meeting_id=m["id"], session_uid="sess-uid")
        await repo.set_bot_container(meeting_id=m["id"], bot_container_id="wl-1")
        repo.set_status(m["id"], "requested")
        app = create_app(open_callbacks=True, meeting_repo=repo)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            for st in WALK[walk]:
                assert (await c.post(LIFECYCLE, json={"connection_id": "sess-uid", "status": st})).status_code == 200
            if stop_requested:
                repo._meetings[m["id"]]["data"]["stop_requested"] = True
            if walk == "active":
                body = {"connection_id": "sess-uid", "status": "completed", "completion_reason": "stopped"}
            else:
                body = {"connection_id": "sess-uid", "status": "failed", "completion_reason": "stopped",
                        "reason": reason,
                        "join_evidence": {"reason": "stopped_while_joining", "attribution": "user_action",
                                          "source": "bot", "timings": TIMINGS, "node": "node-a"}}
            r = await c.post(LIFECYCLE, json=body)
            assert r.status_code == 200, r.text
        return repo._meetings[m["id"]]
    return asyncio.run(scenario())


@pytest.mark.parametrize("walk,stage", [("joining", "joining"), ("awaiting_admission", "awaiting_admission"),
                                        ("needs_help", "awaiting_admission")])
def test_on_an_unasked_stop_before_admission_is_a_join_failure_and_ours(monkeypatch, walk, stage):
    monkeypatch.setenv("VEXA_RETRY_UNASKED_STOP", "true")
    row = _ends_after(walk, stop_requested=False)
    data, ev = row["data"], row["data"]["join_evidence"]
    assert row["status"] == "failed" and data["failure_stage"] == stage
    assert data["completion_reason"] == "join_failure"
    assert ev["attribution"] == "system_fault" and ev["source"] == "derived"
    assert ev["timings"] == TIMINGS and ev["node"] == "node-a"
    assert disposition(row) is Disposition.RETRY


@pytest.mark.parametrize("walk", ["joining", "awaiting_admission", "needs_help"])
@pytest.mark.parametrize("setting,stop_requested", [(None, False), (None, True), ("true", True)])
def test_off_or_with_a_requested_stop_it_reads_as_the_users(monkeypatch, walk, setting, stop_requested):
    if setting:
        monkeypatch.setenv("VEXA_RETRY_UNASKED_STOP", setting)
    row = _ends_after(walk, stop_requested=stop_requested)
    assert row["data"]["completion_reason"] == "stopped"
    assert row["data"]["join_evidence"]["attribution"] == "user_action"
    assert disposition(row) is Disposition.USER_STOPPED


def test_on_an_admitted_bots_stopped_is_left_as_it_is(monkeypatch):
    monkeypatch.setenv("VEXA_RETRY_UNASKED_STOP", "true")
    row = _ends_after("active", stop_requested=False)
    assert row["status"] == "completed" and row["data"]["completion_reason"] == "stopped"


@pytest.mark.parametrize("setting", [None, "true"])
def test_a_bot_that_would_not_join_without_the_chat_is_not_sent_again(monkeypatch, setting):
    if setting:
        monkeypatch.setenv("VEXA_RETRY_UNASKED_STOP", setting)
    row = _ends_after("joining", stop_requested=False, reason="chat_not_readable")
    assert row["data"]["completion_reason"] == "stopped"
    assert row["data"]["join_evidence"]["attribution"] == "unknown", "nobody stopped it"
    assert not disposition(row).dispatchable
