"""The waiting row of two events on one link over the REAL SQL (outputs/transcripts/sql.py): marked in the
INSERT and in a patch, unmarked with the link. Opt-in: MEETING_API_TEST_DATABASE_URL."""
from __future__ import annotations

import asyncio
import os

import pytest

from vexa_meeting_api.schedule.calendar_sync.sync import LINK_IN_USE
from vexa_meeting_api.schedule.calendar_sync.tests.test_shared_link import AFTER, DAILY, PRODUCT, ROOM, USER, _by_hand, _rows, _sync
from tests.postgres.test_room_history import _EVENT_TIME

URL = os.getenv("MEETING_API_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="set MEETING_API_TEST_DATABASE_URL to an empty Postgres database")


def _with_store(check):
    async def go():
        from sqlalchemy import text
        from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

        from vexa_meeting_api.outputs.transcripts.sql import SqlAlchemyTranscriptStore
        from vexa_meeting_api.meeting.tables.models import Base

        engine = create_async_engine(URL)
        async with engine.begin() as c:
            await c.execute(text(_EVENT_TIME))
            await c.run_sync(Base.metadata.drop_all)
            await c.run_sync(Base.metadata.create_all)
        store = SqlAlchemyTranscriptStore(async_sessionmaker(engine, expire_on_commit=False))
        try:
            await check(store)
        finally:
            async with engine.begin() as c:
                await c.run_sync(Base.metadata.drop_all)
            await engine.dispose()

    asyncio.run(go())


@pytest.mark.parametrize("first", [(DAILY,), (PRODUCT,)])
def test_the_waiting_row_is_marked_until_it_has_the_link(first):
    async def check(store):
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

    _with_store(check)


@pytest.mark.parametrize("taken_off", [False, True])
def test_a_plan_by_hand_gets_its_link_back_unless_the_user_took_it_off(taken_off):
    async def check(store):
        plan = await _by_hand(store, AFTER)
        await _sync(store, PRODUCT)
        row = (await _rows(store))["By hand"]
        assert row["native_meeting_id"] is None and row["data"]["auto_join_waiting"]["link"]["native_meeting_id"] == ROOM
        if taken_off:
            await store.update_planned_meeting(USER, plan, {"platform": "unknown", "native_meeting_id": None})
        await _sync(store)
        await _sync(store)
        row = (await _rows(store))["By hand"]
        assert row["native_meeting_id"] == (None if taken_off else ROOM) and "auto_join_waiting" not in row["data"]

    _with_store(check)
