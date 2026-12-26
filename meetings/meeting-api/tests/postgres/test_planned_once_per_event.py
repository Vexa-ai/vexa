"""Two creates for one calendar event without a link, at once, over the REAL SQL
(meeting/record/sql_planned.py): one row. Opt-in: MEETING_API_TEST_DATABASE_URL."""
from __future__ import annotations

import asyncio
import os

import pytest

from tests.postgres.test_room_history import _EVENT_TIME

URL = os.getenv("MEETING_API_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="set MEETING_API_TEST_DATABASE_URL to an empty Postgres database")

USER = 7


def test_two_creates_at_once_for_one_calendar_event_without_a_link_make_one_row():
    async def go():
        from sqlalchemy import select, text
        from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

        from vexa_meeting_api.meeting.tables.models import Base, Meeting
        from vexa_meeting_api.outputs.transcripts.sql import SqlAlchemyTranscriptStore

        engine = create_async_engine(URL)
        async with engine.begin() as c:
            await c.execute(text(_EVENT_TIME))
            await c.run_sync(Base.metadata.drop_all)
            await c.run_sync(Base.metadata.create_all)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        store = SqlAlchemyTranscriptStore(sessions)
        try:
            def create():
                return store.create_planned_meeting(
                    USER, platform="unknown", native_meeting_id=None, title="Standup",
                    scheduled_at="2026-07-10T15:00:00Z", calendar_uid="evt-1",
                    calendar_source={"id": "cal-1", "name": "Work", "uid": "evt-1"})
            results = await asyncio.gather(create(), create())
            async with sessions() as db:
                rows = (await db.execute(select(Meeting.id).where(Meeting.user_id == USER))).scalars().all()
            return results, rows
        finally:
            async with engine.begin() as c:
                await c.run_sync(Base.metadata.drop_all)
            await engine.dispose()

    results, rows = asyncio.run(go())
    assert len(rows) == 1
    assert sorted("error" in r for r in results) == [False, True]
