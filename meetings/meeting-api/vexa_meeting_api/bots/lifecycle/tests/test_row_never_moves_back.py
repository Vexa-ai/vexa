"""A report writes its status over a meeting row only when it takes the meeting forward from the status the row
has, whatever the record of the process that got the report says. Two applications over one repository are two
replicas."""
from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

from vexa_meeting_api import create_app
from vexa_meeting_api.bots.lifecycle.status import BotStatus, PERSISTED_STATUS_TO_BOT_STATUS, moves_row_forward
from vexa_meeting_api.bots.spawn.fakes import InMemoryMeetingRepo

ENDPOINT = "/bots/internal/callback/lifecycle"
J, A, H, L, C, F = (BotStatus.JOINING, BotStatus.AWAITING_ADMISSION, BotStatus.NEEDS_HELP, BotStatus.ACTIVE,
                    BotStatus.COMPLETED, BotStatus.FAILED)

FORWARD = {
    "requested": {J, A, H, L, C, F},
    "joining": {A, H, L, C, F},
    "awaiting_admission": {H, L, C, F},
    "needs_help": {A, L, C, F},
    "active": {C, F},
    "stopping": {C, F},
    "completed": set(),
    "failed": set(),
    "a status of another release": {J, A, H, L, C, F},
}


def test_every_status_of_a_row_is_listed():
    assert set(PERSISTED_STATUS_TO_BOT_STATUS) <= set(FORWARD)


@pytest.mark.parametrize("row", FORWARD)
@pytest.mark.parametrize("to", list(BotStatus))
def test_what_may_be_written_over_a_row(row, to):
    assert moves_row_forward(row, to) is (to in FORWARD[row])


class _Replicas:
    def __init__(self, count: int = 2) -> None:
        self.repo = InMemoryMeetingRepo()
        self.meeting = asyncio.run(self.repo.create_meeting(
            user_id=1, platform="google_meet", native_meeting_id="m1", data={}))["id"]
        asyncio.run(self.repo.create_session(meeting_id=self.meeting, session_uid="s"))
        self.apps = [create_app(open_callbacks=True, meeting_repo=self.repo) for _ in range(count)]
        self.doors = [TestClient(app) for app in self.apps]

    def report(self, replica: int, status: str, **fields):
        return self.doors[replica].post(ENDPOINT, json={"connection_id": "s", "status": status, **fields})

    @property
    def row(self) -> dict:
        return self.repo._meetings[self.meeting]


@pytest.mark.parametrize("late", ["awaiting_admission", "needs_help"])
def test_a_late_report_at_another_replica_leaves_an_active_meeting_active(late):
    both = _Replicas()
    assert both.report(0, "joining").status_code == 200
    assert both.report(1, "active").status_code == 200
    trail = list(both.row["data"]["status_transition"])

    answer = both.report(0, late)

    assert answer.status_code == 409 and answer.json()["from"] == "active"
    assert both.row["status"] == "active" and both.row["data"]["status_transition"] == trail
    assert [e["data"]["status_change"]["new_status"] for e in both.apps[0].state.status_change_webhooks] == ["joining"]
    # The replica goes on from the row: the end is the end of a bot that was in the meeting.
    assert both.report(0, "completed", completion_reason="stopped").status_code == 200
    assert both.row["status"] == "completed"
    assert [e["to"] for e in both.row["data"]["status_transition"]] == ["joining", "active", "completed"]


def _trail(replicas) -> list:
    return [(e["from"], e["to"]) for e in replicas.row["data"]["status_transition"]]


def test_an_end_at_a_replica_that_saw_only_joining_keeps_the_waiting_room():
    both = _Replicas()
    both.report(0, "joining")
    both.report(1, "awaiting_admission")

    assert both.report(0, "failed", completion_reason="awaiting_admission_timeout").status_code == 200

    assert _trail(both) == [(None, "joining"), ("joining", "awaiting_admission"), ("awaiting_admission", "failed")]
    assert both.row["data"]["failure_stage"] == "awaiting_admission"
    told = both.apps[0].state.status_change_webhooks[-1]["data"]["status_change"]
    assert (told["old_status"], told["new_status"]) == ("awaiting_admission", "failed")


def test_a_bot_that_broke_off_in_the_meeting_is_not_recorded_as_still_joining():
    both = _Replicas()
    both.report(0, "joining")
    both.report(1, "active")

    assert both.report(0, "failed", completion_reason="join_failure", exit_code=1).status_code == 200

    assert _trail(both) == [(None, "joining"), ("joining", "active"), ("active", "failed")]
    assert both.row["data"]["failure_stage"] == "active"


def test_a_call_for_help_at_a_replica_that_saw_only_joining_keeps_the_waiting_room():
    both = _Replicas()
    both.report(0, "joining")
    both.report(1, "awaiting_admission")

    assert both.report(0, "needs_help", reason="waiting_room_timeout_approaching").status_code == 200

    assert _trail(both) == [(None, "joining"), ("joining", "awaiting_admission"), ("awaiting_admission", "needs_help")]


def test_a_status_entered_twice_keeps_what_was_between():
    both = _Replicas()
    both.report(0, "joining")
    both.report(0, "awaiting_admission")
    both.report(1, "needs_help", reason="consent_required")
    both.report(1, "awaiting_admission")

    assert both.report(0, "failed", completion_reason="awaiting_admission_timeout").status_code == 200

    assert [to for _, to in _trail(both)] == ["joining", "awaiting_admission", "needs_help", "awaiting_admission",
                                              "failed"]


def test_active_sent_again_to_another_replica_is_a_repeat():
    both = _Replicas()
    both.report(0, "joining")
    both.report(1, "active")
    trail = list(both.row["data"]["status_transition"])

    assert both.report(0, "active").status_code == 200
    assert both.row["data"]["status_transition"] == trail
    assert len(both.apps[0].state.status_change_webhooks) == 1      # `joining` only: the start is told once


def test_active_after_a_stop_keeps_the_stop():
    both = _Replicas()
    both.report(0, "joining")
    both.report(1, "active")
    both.row.update(status="stopping")
    both.row["data"]["stop_requested"] = True

    assert both.report(0, "active").status_code == 200
    assert both.row["status"] == "stopping"
    both.report(0, "completed", completion_reason="left_alone")
    assert both.row["status"] == "completed" and both.row["data"]["completion_reason"] == "stopped"


def test_a_report_whose_write_failed_does_not_hold_back_the_next_one():
    one = _Replicas(1)
    write, one.repo.update_meeting_status = one.repo.update_meeting_status, _down
    one.report(0, "joining")
    assert one.row["status"] == "requested"
    one.repo.update_meeting_status = write

    assert one.report(0, "active").status_code == 200
    assert one.row["status"] == "active"


def test_an_end_whose_write_failed_is_asked_again_and_taken_when_sent_again():
    one = _Replicas(1)
    one.report(0, "joining")
    one.report(0, "active")
    write, one.repo.update_meeting_status = one.repo.update_meeting_status, _down
    assert one.report(0, "completed", completion_reason="left_alone").status_code == 503
    assert one.row["status"] == "active"
    one.repo.update_meeting_status = write

    assert one.report(0, "completed", completion_reason="left_alone").status_code == 200
    assert one.row["status"] == "completed"
    ends = [e for e in one.apps[0].state.status_change_webhooks
            if e["data"]["status_change"]["new_status"] == "completed"]
    assert len(ends) == 1, "the end is told once, when it is stored"


def test_an_end_the_store_refuses_is_not_asked_for_again():
    """A write the database itself refuses would be refused on every repeat, so the bot is not held on it."""
    one = _Replicas(1)
    one.report(0, "joining")
    one.report(0, "active")
    write, one.repo.update_meeting_status = one.repo.update_meeting_status, _refused
    assert one.report(0, "completed", completion_reason="left_alone").status_code == 200
    assert one.row["status"] == "active"
    one.repo.update_meeting_status = write


@pytest.mark.parametrize("finalizer_fails", [False, True])
def test_a_meeting_continued_while_its_end_is_settled_belongs_to_the_next_run(finalizer_fails):
    one = _Replicas(1)
    taken = []

    async def continued_meanwhile(meeting_id):
        # What POST /bots with continue_meeting does to the row, while the transcript is still being written.
        assert one.row["status"] == "completed"
        await one.repo.create_session(meeting_id=meeting_id, session_uid="next")
        one.row.update(status="requested", data={"next_run": True})
        taken.append(meeting_id)
        if finalizer_fails:
            raise ConnectionError("the database is away")
        return 3

    app = create_app(open_callbacks=True, meeting_repo=one.repo, transcript_finalizer=continued_meanwhile)
    one.doors = [TestClient(app)]
    one.report(0, "joining")
    one.report(0, "active")
    assert one.report(0, "completed", completion_reason="left_alone").status_code == 200

    assert taken == [one.meeting]
    assert one.row["status"] == "requested" and one.row["data"] == {"next_run": True}
    answer = one.doors[0].post(ENDPOINT, json={"connection_id": "next", "status": "joining"})
    assert answer.status_code == 200 and one.row["status"] == "joining"


async def _down(**_):
    raise ConnectionError("the database is away")


async def _refused(**_):
    raise ValueError("invalid input value for the row")
