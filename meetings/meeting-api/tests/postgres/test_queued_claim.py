"""A queued start that takes over a plan keeps the plan's earlier run, on real Postgres.

Opt-in: MEETING_API_TEST_DATABASE_URL, as tests/postgres/test_seat_count.py."""
from __future__ import annotations

from vexa_meeting_api.bots.spawn.tests.test_queued_claim import PLAN, ROOM, assert_earlier_run_kept
from tests.postgres.test_seat_count import USER, _run, pytestmark  # noqa: F401


def test_a_queued_start_keeps_the_plans_earlier_run():
    async def body(c):
        plan = await c.row(ROOM, status="idle", data=dict(PLAN))
        row = await c.repo.create_meeting_queued(
            user_id=USER, platform="google_meet", native_meeting_id=ROOM, data={"bot_name": "b"})
        assert row["id"] == plan and row["status"] == "queued"
        assert_earlier_run_kept(row["data"])
        assert_earlier_run_kept((await c.repo.get_meeting(plan))["data"])

    _run(body)
