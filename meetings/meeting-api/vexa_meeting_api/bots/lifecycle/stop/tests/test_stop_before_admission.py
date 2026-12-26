"""A bot stopped on its way in that is let in anyway is taken out within the stop window.

The stop keeps the row's pre-active status, so a bot admitted after the stop reports `active` over a row that
already says stop. The sweep must treat it as a bot asked to leave: give it the stop window from its admission
to leave by itself, then delete its workload and end the row `completed` with the reason `stopped`, live probe
or not.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from vexa_meeting_api import create_app
from vexa_meeting_api.bots.lifecycle.reconcile import reconcile_stale_nonterminal_sweep
from vexa_meeting_api.bots.lifecycle.stop.intent import mark_stop_requested
from vexa_meeting_api.bots.spawn.fakes import InMemoryMeetingRepo
from vexa_meeting_api.bots.spawn.ports import reconcile_grace_for_status

ENDPOINT = "/bots/internal/callback/lifecycle"
WORKLOAD = "wl-late"


class _LiveRuntime:
    """A runtime whose workload runs until it is deleted."""

    def __init__(self):
        self.deleted: list[str] = []

    async def get_workload(self, workload):
        if workload in self.deleted:
            return None
        return {"workloadId": workload, "state": "running"}

    async def delete_workload(self, workload):
        self.deleted.append(workload)


def _ago(seconds: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(seconds=seconds)).isoformat()


def _admitted_after_stop(repo: InMemoryMeetingRepo, stopped_seconds_ago: float,
                         admitted_seconds_ago: float | None = None) -> tuple[dict, TestClient]:
    m = asyncio.run(repo.create_meeting(
        user_id=1, platform="google_meet", native_meeting_id="abc-defg-hij", data={},
    ))
    asyncio.run(repo.create_session(meeting_id=m["id"], session_uid="sess-uid"))
    repo.set_status(m["id"], "requested")
    repo._meetings[m["id"]]["bot_container_id"] = WORKLOAD
    client = TestClient(create_app(open_callbacks=True, meeting_repo=repo))
    for status in ("joining", "awaiting_admission"):
        assert client.post(ENDPOINT, json={"connection_id": "sess-uid", "status": status}).status_code == 200

    asyncio.run(mark_stop_requested(repo, dict(repo._meetings[m["id"]])))
    assert repo._meetings[m["id"]]["status"] == "awaiting_admission"

    assert client.post(ENDPOINT, json={"connection_id": "sess-uid", "status": "active"}).status_code == 200
    row = repo._meetings[m["id"]]
    assert row["status"] == "active" and row["data"]["stop_requested"] is True
    row["data"]["stop_requested_at"] = _ago(stopped_seconds_ago)
    admitted = stopped_seconds_ago if admitted_seconds_ago is None else admitted_seconds_ago
    (entry,) = [t for t in row["data"]["status_transition"] if t.get("to") == "active"]
    entry["timestamp"] = _ago(admitted)
    row["updated_at"] = datetime.now(timezone.utc).isoformat()   # the live bot keeps writing
    return m, client


def _sweep(repo, client, runtime) -> int:
    async def post(body: dict):
        return client.post(ENDPOINT, json=body).status_code

    return asyncio.run(reconcile_stale_nonterminal_sweep(
        repo, runtime, post, stop_grace=45.0, active_grace=300.0, preactive_grace=660.0,
        log=logging.getLogger("test.stop-before-admission"), untracked_grace=600.0, untracked_since={},
    ))


def test_a_bot_let_in_after_its_stop_is_taken_out_after_the_stop_window():
    repo, runtime = InMemoryMeetingRepo(), _LiveRuntime()
    m, client = _admitted_after_stop(repo, stopped_seconds_ago=50)
    assert _sweep(repo, client, runtime) == 1
    row = repo._meetings[m["id"]]
    assert runtime.deleted == [WORKLOAD]
    assert (row["status"], row["data"]["completion_reason"]) == ("completed", "stopped")


def test_inside_the_stop_window_the_bot_is_left_to_leave_by_itself():
    repo, runtime = InMemoryMeetingRepo(), _LiveRuntime()
    m, client = _admitted_after_stop(repo, stopped_seconds_ago=30)
    assert _sweep(repo, client, runtime) == 0
    assert runtime.deleted == []
    assert repo._meetings[m["id"]]["status"] == "active"


def test_an_active_bot_without_a_stop_keeps_the_active_window():
    assert reconcile_grace_for_status("active", 45, 300, 660) == 300
    assert reconcile_grace_for_status("active", 45, 300, 660, stop_requested=True) == 45


def test_a_bot_let_in_long_after_its_stop_has_the_window_from_its_admission():
    repo, runtime = InMemoryMeetingRepo(), _LiveRuntime()
    m, client = _admitted_after_stop(repo, stopped_seconds_ago=600, admitted_seconds_ago=10)
    assert _sweep(repo, client, runtime) == 0
    assert runtime.deleted == []
    repo2, runtime2 = InMemoryMeetingRepo(), _LiveRuntime()
    m2, client2 = _admitted_after_stop(repo2, stopped_seconds_ago=600, admitted_seconds_ago=50)
    assert _sweep(repo2, client2, runtime2) == 1
    assert repo2._meetings[m2["id"]]["status"] == "completed"


def test_an_admission_time_past_the_waiting_room_budget_does_not_put_the_end_off():
    repo, runtime = InMemoryMeetingRepo(), _LiveRuntime()
    m, client = _admitted_after_stop(repo, stopped_seconds_ago=3600, admitted_seconds_ago=-86400)
    assert _sweep(repo, client, runtime) == 1
    assert runtime.deleted == [WORKLOAD]
