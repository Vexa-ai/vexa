"""Continuing a meeting whose row is gone, on real Postgres.

Opt-in: MEETING_API_TEST_DATABASE_URL, as tests/postgres/test_seat_count.py."""
from __future__ import annotations

import pytest

from vexa_meeting_api.bots.spawn.ports import DuplicateMeeting
from tests.postgres.test_seat_count import USER, _run, pytestmark  # noqa: F401


def test_continuing_a_meeting_whose_row_is_gone_is_refused_as_taken():
    async def body(c):
        mid = await c.row("aaa-aaaa-aaa", status="completed")
        await c.sql("DELETE FROM meetings WHERE id = :id", id=mid)
        with pytest.raises(DuplicateMeeting, match="no longer exists"):
            await c.repo.reopen_meeting(meeting_id=mid, user_id=USER)

    _run(body)
