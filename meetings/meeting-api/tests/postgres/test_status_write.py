"""What a status write and a billing write leave of a meeting row, over the REAL SQL (bots/spawn/sql).
Opt-in: MEETING_API_TEST_DATABASE_URL."""
from __future__ import annotations

import asyncio
import os

import pytest

from vexa_meeting_api.bots.lifecycle.status import BotStatus, moves_row_forward
from tests.postgres.test_room_history import _EVENT_TIME

URL = os.getenv("MEETING_API_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="set MEETING_API_TEST_DATABASE_URL to an empty Postgres database")


def with_repo(scenario):
    """Run `scenario(repo, sessions)` over empty tables."""
    async def go():
        from sqlalchemy import text
        from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

        from vexa_meeting_api.bots.spawn.sql.meeting_repo import SqlAlchemyMeetingRepo
        from vexa_meeting_api.meeting.tables.models import Base

        engine = create_async_engine(URL)
        async with engine.begin() as c:
            await c.execute(text(_EVENT_TIME))
            await c.run_sync(Base.metadata.drop_all)
            await c.run_sync(Base.metadata.create_all)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        try:
            await scenario(SqlAlchemyMeetingRepo(sessions), sessions)
        finally:
            async with engine.begin() as c:
                await c.run_sync(Base.metadata.drop_all)
            await engine.dispose()

    asyncio.run(go())


def test_only_a_status_that_moves_the_row_forward_is_written():
    async def scenario(repo, _sessions):
        row = await repo.create_meeting(user_id=1, platform="google_meet", native_meeting_id="m", data={})
        await repo.create_session(meeting_id=row["id"], session_uid="s")

        async def write(status: BotStatus):
            return await repo.update_meeting_status(
                session_uid="s", status=status.value, data={"last": status.value},
                only_over=lambda present: moves_row_forward(present, status))

        assert (await write(BotStatus.ACTIVE))["status"] == "active"
        assert await write(BotStatus.JOINING) is None
        kept = await repo.get_meeting_by_session(session_uid="s")
        assert (kept["status"], kept["data"]["last"]) == ("active", "active")
        assert (await write(BotStatus.COMPLETED))["status"] == "completed"

    with_repo(scenario)
