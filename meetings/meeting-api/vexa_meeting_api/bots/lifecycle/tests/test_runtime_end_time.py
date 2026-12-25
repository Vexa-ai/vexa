"""A bot whose end the sweep finds keeps the time the runtime saw its workload stop, marked as the runtime's.

The bot's own times (``timestamp_source: producer``) are the only ones the service facts are rated from, so a
time the runtime gave is kept beside them and never read as one of them.
"""
from __future__ import annotations

import asyncio
import logging

from vexa_meeting_api.bots.lifecycle.provenance import build_service_provenance
from vexa_meeting_api.bots.lifecycle.reconcile import reconcile_stale_nonterminal_sweep
from vexa_meeting_api.bots.lifecycle.sink import LifecycleSink
from vexa_meeting_api.bots.lifecycle.status import TransitionSource

STOPPED_AT = "2026-12-24T10:00:30+00:00"
LOG = logging.getLogger("test_runtime_end_time")


class _Repo:
    async def list_stale_nonterminal(self, **_):
        return [(41, "active", "sess-41", "wl-41", False)]


class _Runtime:
    def __init__(self, info: dict):
        self.info, self.deleted = info, []

    async def get_workload(self, workload):
        return dict(self.info, workloadId=workload)

    async def delete_workload(self, workload):
        self.deleted.append(workload)


def _swept(info: dict) -> dict:
    posted: list[dict] = []

    async def post(event: dict):
        posted.append(event)
        return 200

    count = asyncio.run(reconcile_stale_nonterminal_sweep(
        _Repo(), _Runtime(info), post, stop_grace=0, active_grace=0, log=LOG))
    assert count == 1
    (event,) = posted
    return event


def test_the_sweeps_end_carries_the_runtimes_stop_time():
    event = _swept({"state": "stopped", "stoppedAt": STOPPED_AT, "exitCode": 137})
    assert event["status"] == "completed"
    assert event["runtime_timestamp"] == STOPPED_AT
    assert "timestamp" not in event                     # never passed off as the bot's own time


def test_a_stop_time_without_a_zone_is_left_out():
    event = _swept({"state": "stopped", "stoppedAt": "2026-12-24T10:00:30"})
    assert "runtime_timestamp" not in event


def _ended(source: TransitionSource) -> list[dict]:
    sink = LifecycleSink()
    sink.apply_change({"connection_id": "c1", "status": "joining", "timestamp": "2026-12-24T09:59:00+00:00"})
    sink.apply_change({"connection_id": "c1", "status": "active", "timestamp": "2026-12-24T09:59:30+00:00"})
    change = sink.apply_change(
        {"connection_id": "c1", "status": "completed", "completion_reason": "left_alone",
         "runtime_timestamp": STOPPED_AT},
        transition_source=source, force_terminal_on_destroy=source is TransitionSource.RUNTIME_DESTROY)
    return change.record.status_transition


def test_the_trail_keeps_the_runtimes_time_marked_as_the_runtimes():
    trail = _ended(TransitionSource.RUNTIME_DESTROY)
    end = trail[-1]
    assert end["to"] == "completed"
    assert end["timestamp"] == STOPPED_AT
    assert end["timestamp_source"] == "runtime"
    # The service facts still read only the bot's own times: this end is not rated as served time.
    facts = build_service_provenance({"status": "completed",
                                      "data": {"transcription_provider": "vexa", "status_transition": trail}})
    assert facts is None


def test_a_bot_cannot_claim_the_runtimes_time_for_itself():
    end = _ended(TransitionSource.BOT_CALLBACK)[-1]
    assert end["timestamp_source"] == "receiver"
    assert end["timestamp"] != STOPPED_AT


def test_the_runtimes_time_reaches_the_stored_row_through_the_shared_entry(monkeypatch):
    """The sweep's end goes through the same entry a bot's callback takes (contract, row write, webhook)."""
    monkeypatch.setenv("MEETING_TOKEN_SECRET", "test-admin-token")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.example.test")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "tok-test")
    import functools
    import json

    from fastapi.testclient import TestClient

    from vexa_meeting_api import create_app
    from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo

    secret, repo, runtime = "test-admin-token", InMemoryMeetingRepo(), FakeRuntimeClient()
    app = create_app(meeting_repo=repo, runtime=runtime, token_secret=secret)
    with TestClient(app) as client:
        spawned = client.post("/bots", headers={"x-user-id": "7"},
                              json={"platform": "google_meet", "native_meeting_id": "rt-end-1"})
        assert spawned.status_code < 300
        meeting_id = spawned.json()["id"]
        call = client.portal.call
        conn = call(functools.partial(repo.list_sessions, meeting_id=meeting_id))[-1]
        token = json.loads(runtime.specs[0]["env"]["VEXA_BOT_CONFIG"])["token"]
        for status, at in (("joining", "2026-12-24T09:59:00+00:00"), ("active", "2026-12-24T09:59:30+00:00")):
            assert client.post("/bots/internal/callback/lifecycle",
                               json={"connection_id": conn, "status": status, "timestamp": at},
                               headers={"Authorization": f"Bearer {token}"}).status_code == 200

        class _Stale:
            async def list_stale_nonterminal(self, **_):
                return [(meeting_id, "active", conn, "wl-rt", False)]

        async def end_meeting(body: dict) -> int:
            from vexa_meeting_api.bots.lifecycle.status import TransitionSource

            status_code, _ = await app.state.apply_lifecycle_event(
                body, transition_source=TransitionSource.RUNTIME_DESTROY, force_terminal_on_destroy=True)
            return status_code

        swept = call(functools.partial(
            reconcile_stale_nonterminal_sweep, _Stale(),
            _Runtime({"state": "stopped", "stoppedAt": STOPPED_AT}), end_meeting,
            stop_grace=0, active_grace=0, log=LOG))
        assert swept == 1
        row = call(functools.partial(repo.get_meeting, meeting_id))
    assert row["status"] == "completed"
    end = row["data"]["status_transition"][-1]
    assert (end["to"], end["timestamp"], end["timestamp_source"]) == ("completed", STOPPED_AT, "runtime")


def test_an_end_the_entry_could_not_store_is_not_counted():
    async def post(event: dict):
        return 503

    count = asyncio.run(reconcile_stale_nonterminal_sweep(
        _Repo(), _Runtime({"state": "stopped", "stoppedAt": STOPPED_AT}), post,
        stop_grace=0, active_grace=0, log=LOG))
    assert count == 0


def test_a_lost_workload_whose_end_could_not_be_stored_keeps_its_window_open():
    from vexa_meeting_api.bots.lifecycle.reconcile.untracked import escalate_untracked_zombie

    async def post(event: dict):
        return 503

    tracker = {41: 0.0}
    ended = asyncio.run(escalate_untracked_zombie(41, "active", "sess-41", "wl-41", post, tracker,
                                                  grace=600, log=LOG))
    assert (ended, tracker) == (False, {41: 0.0})
