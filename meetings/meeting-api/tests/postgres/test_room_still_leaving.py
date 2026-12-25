"""A start in a room whose earlier bot of the same account is still leaving, on real Postgres: 409 with
``Retry-After``, not the unique index's bare 409, and a start once that bot has left.

Opt-in: MEETING_API_TEST_DATABASE_URL, as tests/postgres/test_seat_count.py."""
from __future__ import annotations

from tests.postgres.test_seat_count import _run, _token_secret, pytestmark  # noqa: F401

ROOM = "abc-defg-hij"


def test_a_start_while_the_earlier_bot_leaves_is_told_when_to_retry():
    async def body(c):
        first = await c.post(ROOM)
        assert first.status_code == 201, first.text
        await c.status(first.json()["id"], "stopping")

        again = await c.post(ROOM)
        assert again.status_code == 409, again.text
        assert again.headers.get("retry-after") == "10" and "still leaving" in again.text
        assert len(c.runtime.specs) == 1

        await c.status(first.json()["id"], "completed")
        after = await c.post(ROOM)
        assert after.status_code == 201, after.text
        assert len(c.runtime.specs) == 2

    _run(body)


def test_a_queued_start_while_the_earlier_bot_leaves_is_told_when_to_retry():
    import pytest

    from vexa_meeting_api.bots.spawn.errors import RoomStillLeaving

    async def body(c):
        leaving = await c.row(ROOM, status="stopping")
        with pytest.raises(RoomStillLeaving):
            await c.repo.create_meeting_queued(user_id=7, platform="google_meet", native_meeting_id=ROOM, data={})
        await c.status(leaving, "completed")
        row = await c.repo.create_meeting_queued(user_id=7, platform="google_meet", native_meeting_id=ROOM, data={})
        assert row["status"] == "queued"

    _run(body)
