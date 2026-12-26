"""A queued start that takes over a plan keeps the plan's earlier run, as a direct start does: its hot
launch moves to ``bot_hot_before`` and its ending to ``completion_history``. OFFLINE over the fakes; the
Postgres side is tests/postgres/test_queued_claim.py."""
from __future__ import annotations

import asyncio

from vexa_meeting_api.bots.spawn.fakes import InMemoryMeetingRepo

ROOM = "abc-defg-hij"
#: A plan an older version left with its earlier run still on it.
PLAN = {"title": "plan", "bot_hot": {"fingerprint": "f", "launched": 1}, "bot_hot_ran": {"joined": True},
        "completion_reason": "left_alone", "status_transition": [{"to": "active"}, {"to": "completed"}]}


def assert_earlier_run_kept(data: dict) -> None:
    assert not {"bot_hot", "bot_hot_ran", "completion_reason"} & data.keys(), data
    assert data["bot_hot_before"] == [{"bot_hot": {"fingerprint": "f", "launched": 1}, "bot_hot_ran": {"joined": True},
                                       "status": "completed", "completion_reason": "left_alone"}]
    assert [h["completion_reason"] for h in data["completion_history"]] == ["left_alone"]
    assert data["title"] == "plan" and data["bot_name"] == "b"


def test_a_queued_start_keeps_the_plans_earlier_run():
    repo = InMemoryMeetingRepo()
    plan = repo._table.insert(user_id=7, platform="google_meet", native_meeting_id=ROOM, status="idle", data=dict(PLAN))
    row = asyncio.run(repo.create_meeting_queued(
        user_id=7, platform="google_meet", native_meeting_id=ROOM, data={"bot_name": "b"}))
    assert row["id"] == plan["id"] and row["status"] == "queued"
    assert_earlier_run_kept(row["data"])
