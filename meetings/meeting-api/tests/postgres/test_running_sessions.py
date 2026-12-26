"""A Redis that came back without its data: each running meeting's newest bot gets its Redis user
again, read from the meetings table. On real Postgres.

Opt-in like test_seat_count.py, whose app and helpers it uses."""
from __future__ import annotations

from tests.postgres.test_seat_count import _run, pytestmark  # noqa: F401
from vexa_meeting_api.bots.spawn.tests.test_workload_redis import SECRET, SERVICE_URL, FakeAsyncRedis
from vexa_meeting_api.bots.spawn.workload_redis import BotRedisUsers, user_for


def test_an_emptied_redis_gets_the_users_of_running_meetings_newest_bots_again():
    async def body(c):
        live = await c.row("aaa-aaaa-aaa", status="active")
        done = await c.row("bbb-bbbb-bbb", status="completed")
        await c.repo.create_session(meeting_id=live, session_uid="s-old")
        await c.repo.create_session(meeting_id=live, session_uid="s-new")
        await c.repo.create_session(meeting_id=done, session_uid="s-ended")
        assert await c.repo.list_running_sessions() == [("s-new", live)]

        r = FakeAsyncRedis()                    # no users, no index: Redis lost its data
        users = BotRedisUsers(r, SERVICE_URL, secret=SECRET, max_age_sec=3600,
                              running_sessions=c.repo.list_running_sessions)
        assert await users.restore() == 1
        assert set(r.users) == {user_for("s-new")} and set(r.index) == {user_for("s-new")}

    _run(body)
