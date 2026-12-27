"""Two passes that read a due respawn at the same moment: one of them gets the meeting, on real Postgres.

Opt-in: MEETING_API_TEST_DATABASE_URL, as tests/postgres/test_seat_count.py."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from vexa_meeting_api.bots.lifecycle.meet_respawn.block import KEY, PENDING, SPAWNING
from vexa_meeting_api.bots.spawn.respawn_sweep import _claim
from tests.postgres.test_seat_count import _run, pytestmark  # noqa: F401

DUE = {"state": PENDING, "next_at": "2026-11-02T10:00:00+00:00", "attempts": [{"node": "a", "at": 1.5}], "spawn": {}}


def test_two_passes_that_read_together_claim_a_respawn_once():
    async def body(c):
        mid = await c.row("abc-defg-hij", status="joining", data={KEY: DUE, "other": "kept"})
        together, read = asyncio.Barrier(2), c.repo.get_meeting

        async def read_together(meeting_id):
            row = await read(meeting_id)
            await together.wait()
            return row

        c.repo.get_meeting = read_together
        [item] = await c.repo.list_meet_respawns()
        now = datetime.now(timezone.utc)
        rows = await asyncio.wait_for(asyncio.gather(*(_claim(c.repo, item, now) for _ in range(2))), 10)
        assert sorted(row is not None for row in rows) == [False, True]
        data = (await read(mid))["data"]
        assert data[KEY] == {**DUE, "state": SPAWNING} and data["other"] == "kept"

    _run(body)
