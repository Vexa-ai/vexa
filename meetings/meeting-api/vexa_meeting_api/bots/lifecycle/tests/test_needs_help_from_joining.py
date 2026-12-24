"""`joining -> needs_help`: a pre-lobby escalation must land, keep its reason, and stay truthfully ours.

When the bot meets Google Meet's "Gemini is taking notes" dialog the join layer escalates
`needs_help` with reason `consent_required` (`modules/join/src/googlemeet/admission.ts`), before any
waiting room.

Pinned here, end to end on the receiver:

  * the machine accepts `joining -> needs_help`, and `needs_help -> awaiting_admission` when the waiting
    room shows late;
  * the escalation reason survives the terminal on the `needs_help` hop of `status_transition[]`;
  * a `failed` off a PRE-lobby `needs_help` is staged `joining` and evidenced `never_reached_lobby` /
    `system_fault`, never "the host did not admit" (`awaiting_admission_timeout` / `host_action`);
  * the same holds after a meeting-api restart (rehydrated record, persisted trail only);
  * downstream, `needs_help` is pre-active: a dead workload FAILS it (never `completed`), a user
    stop deletes its workload, is held to the short stop window, and keeps the status instead of
    writing `stopping` (which rehydrates as ACTIVE).

Negative control: the lobby path (`joining -> awaiting_admission -> needs_help -> failed`) still
stages `awaiting_admission`.
"""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from vexa_meeting_api import create_app
from vexa_meeting_api.bots.spawn.fakes import InMemoryMeetingRepo
from vexa_meeting_api.bots.spawn.ports import WorkloadUnknown
from vexa_meeting_api.bots.lifecycle.record import MeetingStore
from vexa_meeting_api.bots.lifecycle.sink import LifecycleSink
from vexa_meeting_api.bots.lifecycle.status import BotStatus, FailureStage, can_transition

ENDPOINT = "/bots/internal/callback/lifecycle"
NO_INDICATORS = (
    "Bot failed to join the Google Meet meeting — no meeting indicators found within timeout"
)


def _seed(repo: InMemoryMeetingRepo, *, status: str, session_uid: str = "sess-uid", data=None) -> dict:
    m = asyncio.run(repo.create_meeting(
        user_id=1, platform="google_meet", native_meeting_id="abc-defg-hij", data=data or {},
    ))
    asyncio.run(repo.create_session(meeting_id=m["id"], session_uid=session_uid))
    repo.set_status(m["id"], status)
    return m


def _post(client: TestClient, **event):
    r = client.post(ENDPOINT, json={"connection_id": "sess-uid", **event})
    assert r.status_code == 200, r.text
    return r


def _failed_no_indicators(client: TestClient) -> None:
    _post(client, status="failed", exit_code=1, completion_reason="join_failure", reason=NO_INDICATORS)


# ── the machine ──────────────────────────────────────────────────────────────────────────────────


def test_machine_accepts_joining_to_needs_help():
    assert can_transition(BotStatus.JOINING, BotStatus.NEEDS_HELP)
    assert can_transition(BotStatus.NEEDS_HELP, BotStatus.AWAITING_ADMISSION)
    # Never the other way round: a bot in the meeting does not ask for help to get in.
    assert not can_transition(BotStatus.ACTIVE, BotStatus.NEEDS_HELP)
    assert not can_transition(BotStatus.NEEDS_HELP, BotStatus.JOINING)
    assert not can_transition(BotStatus.NEEDS_HELP, BotStatus.COMPLETED)


# ── the seam: joining -> needs_help(consent_required) -> failed ──────────────────────────────────


def test_consent_gate_escalation_persists_reason_and_stays_ours():
    repo = InMemoryMeetingRepo()
    m = _seed(repo, status="requested")
    client = TestClient(create_app(open_callbacks=True, meeting_repo=repo))

    _post(client, status="joining")
    _post(client, status="needs_help", reason="consent_required")
    assert repo._meetings[m["id"]]["status"] == "needs_help"
    _failed_no_indicators(client)

    row = repo._meetings[m["id"]]
    data = row["data"]
    assert row["status"] == "failed"

    # The escalation's WHY is on its own hop, and survives the terminal's own reason.
    hops = [(e.get("from"), e.get("to")) for e in data["status_transition"]]
    assert hops == [(None, "joining"), ("joining", "needs_help"), ("needs_help", "failed")]
    help_hop = data["status_transition"][1]
    assert help_hop["reason"] == "consent_required"
    assert data["reason"] == NO_INDICATORS  # top-level reason is the terminal's, as before

    # Truthful attribution: never past `joining`, so not a lobby, not the host — ours.
    assert data["failure_stage"] == "joining"
    ev = data["join_evidence"]
    assert ev["stage"] == "joining"
    assert ev["reason"] == "never_reached_lobby"
    assert ev["attribution"] == "system_fault"


def test_lobby_escalation_still_stages_awaiting_admission():
    """Negative control: an escalation from the waiting room keeps its lobby."""
    repo = InMemoryMeetingRepo()
    m = _seed(repo, status="requested")
    client = TestClient(create_app(open_callbacks=True, meeting_repo=repo))

    _post(client, status="joining")
    _post(client, status="awaiting_admission")
    _post(client, status="needs_help", reason="waiting_room_timeout_approaching")
    _post(client, status="failed", exit_code=1, completion_reason="awaiting_admission_timeout",
          reason="Bot is still in the Google Meet waiting room after timeout")

    data = repo._meetings[m["id"]]["data"]
    assert data["failure_stage"] == "awaiting_admission"
    assert data["status_transition"][2]["reason"] == "waiting_room_timeout_approaching"
    assert data["join_evidence"]["reason"] == "awaiting_admission_timeout"


def test_a_waiting_room_that_shows_after_the_request_is_the_status_and_the_stage():
    repo = InMemoryMeetingRepo()
    m = _seed(repo, status="requested")
    client = TestClient(create_app(open_callbacks=True, meeting_repo=repo))

    _post(client, status="joining")
    _post(client, status="needs_help", reason="unknown_blocking_state")
    _post(client, status="awaiting_admission")
    assert repo._meetings[m["id"]]["status"] == "awaiting_admission"
    # A dialog over the waiting room: the bot asks again, and that is the status.
    _post(client, status="needs_help", reason="consent_required")
    assert repo._meetings[m["id"]]["status"] == "needs_help"
    _post(client, status="failed", exit_code=1, completion_reason="awaiting_admission_timeout",
          reason="Bot is still in the Google Meet waiting room after timeout")

    data = repo._meetings[m["id"]]["data"]
    assert [(e["to"], e.get("reason")) for e in data["status_transition"]][:4] == [
        ("joining", None), ("needs_help", "unknown_blocking_state"),
        ("awaiting_admission", None), ("needs_help", "consent_required")]
    assert data["failure_stage"] == "awaiting_admission"
    assert data["join_evidence"]["attribution"] == "host_action"


def test_the_waiting_room_is_not_announced_with_the_reason_of_the_request():
    sink = LifecycleSink(store=MeetingStore())
    sink.apply({"connection_id": "c", "status": "joining"})
    sink.apply({"connection_id": "c", "status": "needs_help", "reason": "unknown_blocking_state"})
    change = sink.apply_change({"connection_id": "c", "status": "awaiting_admission"})
    assert (change.new_status, change.reason) == (BotStatus.AWAITING_ADMISSION, None)


def test_needs_help_without_reason_records_no_reason_key():
    sink = LifecycleSink(store=MeetingStore())
    sink.apply({"connection_id": "c", "status": "joining"})
    rec = sink.apply({"connection_id": "c", "status": "needs_help"})
    assert "reason" not in rec.status_transition[-1]


# ── after a restart: the persisted trail, not in-process history, decides the stage ─────────────


def test_rehydrated_pre_lobby_needs_help_fails_at_joining():
    trail = [
        {"from": None, "to": "joining", "source": "bot_callback"},
        {"from": "joining", "to": "needs_help", "source": "bot_callback", "reason": "consent_required"},
    ]
    store = MeetingStore()
    store.rehydrate("c", "needs_help", {"status_transition": trail})
    rec = LifecycleSink(store=store).apply(
        {"connection_id": "c", "status": "failed", "exit_code": 1,
         "completion_reason": "join_failure", "reason": NO_INDICATORS}
    )
    assert rec.history == [BotStatus.FAILED]  # in-process history knows nothing of the lobby
    assert rec.failure_stage is FailureStage.JOINING
    assert rec.join_evidence["attribution"] == "system_fault"
    assert rec.status_transition[1]["reason"] == "consent_required"


def test_rehydrated_lobby_needs_help_fails_at_awaiting_admission():
    trail = [
        {"from": None, "to": "joining"},
        {"from": "joining", "to": "awaiting_admission"},
        {"from": "awaiting_admission", "to": "needs_help", "reason": "unknown_blocking_state"},
    ]
    store = MeetingStore()
    store.rehydrate("c", "needs_help", {"status_transition": trail})
    rec = LifecycleSink(store=store).apply(
        {"connection_id": "c", "status": "failed", "exit_code": 1,
         "completion_reason": "awaiting_admission_timeout"}
    )
    assert rec.failure_stage is FailureStage.AWAITING_ADMISSION


def test_the_lobby_of_an_earlier_run_is_not_this_runs():
    trail = [
        {"from": None, "to": "joining"},
        {"from": "joining", "to": "awaiting_admission"},
        {"from": "awaiting_admission", "to": "failed"},
        {"from": None, "to": "joining"},
        {"from": "joining", "to": "needs_help", "reason": "consent_required"},
    ]
    store = MeetingStore()
    store.rehydrate("c", "needs_help", {"status_transition": trail})
    rec = LifecycleSink(store=store).apply(
        {"connection_id": "c", "status": "failed", "exit_code": 1, "completion_reason": "join_failure"}
    )
    assert rec.failure_stage is FailureStage.JOINING


# ── downstream: needs_help is pre-active ─────────────────────────────────────────────────────────


def test_dead_workload_in_pre_lobby_needs_help_fails_not_completes():
    """A runtime-confirmed destroy of a bot waiting for help: it was never admitted, so
    `failed`, never `completed`."""
    from vexa_meeting_api.bots.lifecycle.reconcile import synthesize_terminal_for_dead_workload

    repo = InMemoryMeetingRepo()
    m = _seed(repo, status="requested")
    repo._meetings[m["id"]]["bot_container_id"] = "wl-help"
    client = TestClient(create_app(open_callbacks=True, meeting_repo=repo))
    _post(client, status="joining")
    _post(client, status="needs_help", reason="consent_required")

    async def _drive(body: dict):
        assert "failure_stage" not in body  # not a lifecycle.v1 FailureStage — the receiver derives it
        assert "join_evidence" not in body  # the sweep cannot know how needs_help was entered
        return client.post(ENDPOINT, json=body).status_code

    assert asyncio.run(synthesize_terminal_for_dead_workload(
        repo, "wl-help", "destroyed", _drive, log=logging.getLogger("test.needs-help"),
    )) is True
    data = repo._meetings[m["id"]]["data"]
    assert repo._meetings[m["id"]]["status"] == "failed"
    assert data["failure_stage"] == "joining"
    assert data["join_evidence"]["attribution"] == "system_fault"


class _Runtime:
    """A runtime that knows no workload (``lost``) or deletes the one it is asked to."""

    def __init__(self, lost: bool = False):
        self.lost, self.deleted = lost, []

    async def get_workload(self, workload):
        return None if self.lost else {"workloadId": workload, "state": "running"}

    async def delete_workload(self, workload):
        if self.lost:
            raise WorkloadUnknown(workload)
        self.deleted.append(workload)


def _stopped_seconds_ago(repo, m, seconds: float, status: str = "needs_help") -> None:
    row = repo._meetings[m["id"]]
    at = (datetime.now(timezone.utc) - timedelta(seconds=seconds)).isoformat()
    row.update(status=status, bot_container_id="wl-help", updated_at=at)
    row["data"].update(stop_requested=True, stop_requested_at=at)


def _sweep(repo, client, runtime, untracked_since=None) -> int:
    from vexa_meeting_api.bots.lifecycle.reconcile import reconcile_stale_nonterminal_sweep

    async def post(body: dict):
        return client.post(ENDPOINT, json=body).status_code

    return asyncio.run(reconcile_stale_nonterminal_sweep(
        repo, runtime, post, stop_grace=45.0, active_grace=300.0, preactive_grace=660.0,
        log=logging.getLogger("test.needs-help"), untracked_grace=600.0,
        untracked_since={} if untracked_since is None else untracked_since,
    ))


@pytest.mark.parametrize("status, torn_down", [("needs_help", ["wl-help"]), ("active", [])])
def test_a_stop_deletes_the_bot_that_waits_for_help_and_only_asks_an_active_one(status, torn_down):
    from vexa_meeting_api.bots.lifecycle.stop.teardown import teardown_stopped

    repo, runtime = InMemoryMeetingRepo(), _Runtime()
    m = _seed(repo, status=status)
    repo._meetings[m["id"]]["bot_container_id"] = "wl-help"
    asyncio.run(teardown_stopped(repo, runtime, [dict(repo._meetings[m["id"]])], {}))
    assert runtime.deleted == torn_down


@pytest.mark.parametrize("path", [("joining",), ("joining", "needs_help"),
                                  ("joining", "awaiting_admission", "needs_help")])
@pytest.mark.parametrize("restarted", [False, True])
@pytest.mark.parametrize("stopped", [False, True])
def test_a_bot_that_was_let_in_cannot_ask_for_help(path, restarted, stopped):
    """A stop and the sweep delete a `needs_help` bot at once, as one with no recording to finish. So a bot in
    the meeting must never get that status: the callback refuses it and the row stays."""
    repo = InMemoryMeetingRepo()
    m = _seed(repo, status="requested")
    client = TestClient(create_app(open_callbacks=True, meeting_repo=repo))
    for status in (*path, "active"):
        _post(client, status=status)
    if stopped:
        repo.set_status(m["id"], "stopping")
    if restarted:
        client = TestClient(create_app(open_callbacks=True, meeting_repo=repo))
    r = client.post(ENDPOINT, json={"connection_id": "sess-uid", "status": "needs_help"})
    assert (r.status_code, r.json()["from"]) == (409, "active")
    assert repo._meetings[m["id"]]["status"] == ("stopping" if stopped else "active")


def test_a_stopped_bot_that_ignores_the_leave_ends_after_the_stop_window():
    repo, runtime = InMemoryMeetingRepo(), _Runtime()
    m = _seed(repo, status="needs_help")
    client = TestClient(create_app(open_callbacks=True, meeting_repo=repo))
    _stopped_seconds_ago(repo, m, 40)
    assert _sweep(repo, client, runtime) == 0
    _stopped_seconds_ago(repo, m, 50)
    assert _sweep(repo, client, runtime) == 1
    row = repo._meetings[m["id"]]
    assert (row["status"], row["data"]["completion_reason"]) == ("failed", "stopped")
    assert runtime.deleted == ["wl-help"]


def test_a_stopped_bot_whose_runtime_lost_it_ends_after_the_stop_window():
    repo = InMemoryMeetingRepo()
    m = _seed(repo, status="needs_help")
    client = TestClient(create_app(open_callbacks=True, meeting_repo=repo))
    _stopped_seconds_ago(repo, m, 120)
    lost = _Runtime(lost=True)
    assert _sweep(repo, client, lost, {m["id"]: time.monotonic() - 40}) == 0
    assert _sweep(repo, client, lost, {m["id"]: time.monotonic() - 50}) == 1
    assert repo._meetings[m["id"]]["status"] == "failed"


def test_a_later_write_to_the_row_does_not_postpone_the_end_of_a_stopped_bot():
    repo = InMemoryMeetingRepo()
    m = _seed(repo, status="needs_help")
    client = TestClient(create_app(open_callbacks=True, meeting_repo=repo))
    _stopped_seconds_ago(repo, m, 50)
    repo._meetings[m["id"]]["updated_at"] = datetime.now(timezone.utc).isoformat()
    assert _sweep(repo, client, _Runtime()) == 1


def test_without_a_stop_the_bot_keeps_the_whole_wait():
    """No stop: the row is held to the waiting-room window, not to the shorter one of an active bot."""
    from vexa_meeting_api.bots.spawn.ports import reconcile_grace_for_status

    assert reconcile_grace_for_status("needs_help", 45, 300, 660) == 660
    assert reconcile_grace_for_status("needs_help", 45, 300, 660, stop_requested=True) == 45
    assert reconcile_grace_for_status("active", 45, 300, 660, stop_requested=True) == 300
    assert reconcile_grace_for_status("awaiting_admission", 45, 300, 660, stop_requested=True) == 660


def test_user_stop_keeps_needs_help_instead_of_stopping():
    """`stopping` rehydrates as ACTIVE and is completed by the sweeps; writing it over a bot that
    never got in is the #807 laundering. A stop keeps `needs_help`."""
    from vexa_meeting_api.bots.lifecycle.stop.intent import mark_stop_requested

    repo = InMemoryMeetingRepo()
    m = _seed(repo, status="needs_help")
    asyncio.run(mark_stop_requested(repo, dict(repo._meetings[m["id"]])))
    row = repo._meetings[m["id"]]
    assert row["status"] == "needs_help"
    assert row["data"].get("stop_requested") is True
