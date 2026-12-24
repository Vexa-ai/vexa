"""The mark an official source leaves on the meeting's row, over the REAL SQL (bots/spawn/sql): an ended run takes
off its own mark and never the mark of the run that continued the meeting. Opt-in: MEETING_API_TEST_DATABASE_URL."""
from __future__ import annotations

import asyncio

from tests.postgres.test_status_write import pytestmark, with_repo  # noqa: F401 - the mark skips without a database
from vexa_meeting_api.bots.spawn.steps.source_grant import KEEP_KEY, forget_source

ONE = {"kind": "jitsi_bridge", "run": "one", "keep": {"room": "a"}}
TWO = {"kind": "jitsi_bridge", "run": "two", "keep": {"room": "b"}}


async def _row(repo):
    row = await repo.create_meeting(user_id=1, platform="jitsi", native_meeting_id="m", data={"title": "t", KEEP_KEY: ONE})
    return await repo.get_meeting(row["id"])


def test_an_ended_run_takes_off_its_own_mark_and_leaves_the_rest_of_the_row():
    async def scenario(repo, _sessions):
        row = await _row(repo)
        await forget_source(repo, {}, row, run="one")
        left = await repo.get_meeting(row["id"])
        assert left["data"].get(KEEP_KEY) is None and left["data"]["title"] == "t"
        assert left["updated_at"] == row["updated_at"]

    with_repo(scenario)


def test_a_late_end_that_waits_for_the_row_leaves_the_next_runs_mark():
    async def scenario(repo, sessions):
        from vexa_meeting_api.meeting.tables.models import Meeting

        row = await _row(repo)                               # what the late end has in hand
        async with sessions() as db:                         # the next run writes its mark, not committed yet
            held = await db.get(Meeting, row["id"], with_for_update=True)
            held.data = {**held.data, KEEP_KEY: TWO}
            await db.flush()
            late = asyncio.create_task(forget_source(repo, {}, row, run="one"))
            await asyncio.sleep(0.3)
            assert not late.done()                           # it waits for the lock, so it cannot act on what it read
            await db.commit()
        await asyncio.wait_for(late, 10)
        assert (await repo.get_meeting(row["id"]))["data"][KEEP_KEY] == TWO

    with_repo(scenario)
