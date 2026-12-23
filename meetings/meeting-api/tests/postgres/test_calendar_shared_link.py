"""The waiting row of two events on one link over the REAL SQL (collector/adapters.py): marked in the
INSERT and in a patch, unmarked with the link. Opt-in: MEETING_API_TEST_DATABASE_URL."""
from __future__ import annotations

import asyncio
import os

import pytest

from vexa_meeting_api.schedule.calendar_sync.service import LINK_IN_USE
from vexa_meeting_api.schedule.calendar_sync.tests.test_shared_link import DAILY, PRODUCT, ROOM, _rows, _sync
from tests.postgres.test_room_history import _EVENT_TIME

URL = os.getenv("MEETING_API_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="set MEETING_API_TEST_DATABASE_URL to an empty Postgres database")


@pytest.mark.parametrize("first", [(DAILY,), (PRODUCT,)])
def test_the_waiting_row_is_marked_until_it_has_the_link(first):
    async def go():
        from sqlalchemy import text
        from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

        from vexa_meeting_api.outputs.transcripts.adapters import SqlAlchemyTranscriptStore
        from vexa_meeting_api.meeting.tables.models import Base

        engine = create_async_engine(URL)
        async with engine.begin() as c:
            await c.execute(text(_EVENT_TIME))
            await c.run_sync(Base.metadata.drop_all)
            await c.run_sync(Base.metadata.create_all)
        store = SqlAlchemyTranscriptStore(async_sessionmaker(engine, expire_on_commit=False))
        try:
            await _sync(store, *first)
            await _sync(store, PRODUCT, DAILY)
            row = (await _rows(store))["PRODUCT"]
            assert row["native_meeting_id"] is None
            assert row["data"]["auto_join_waiting"] == LINK_IN_USE
            again = await _sync(store, PRODUCT, DAILY)
            assert again["counts"] == {"created": 0, "updated": 0, "cancelled": 0}

            await _sync(store, PRODUCT)              # the other event is gone from the calendar
            await _sync(store, PRODUCT)
            row = (await _rows(store))["PRODUCT"]
            assert row["native_meeting_id"] == ROOM and "auto_join_waiting" not in row["data"]
        finally:
            async with engine.begin() as c:
                await c.run_sync(Base.metadata.drop_all)
            await engine.dispose()

    asyncio.run(go())
