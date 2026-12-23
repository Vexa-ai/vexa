"""The transcription run and the replacement over real Postgres: row lock, one transaction, chat kept.

Opt-in: set MEETING_API_TEST_DATABASE_URL to an EMPTY database (postgresql+asyncpg://...).
"""
from __future__ import annotations

import asyncio
import os

import pytest

URL = os.getenv("MEETING_API_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="set MEETING_API_TEST_DATABASE_URL to an empty Postgres database")


@pytest.fixture
async def store_and_meeting():
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from meeting_api.collector.adapters import SqlAlchemyTranscriptStore
    from meeting_api.sessions.models import Base, Meeting, Transcription

    from test_room_history_postgres import _EVENT_TIME

    engine = create_async_engine(URL)
    async with engine.begin() as conn:
        await conn.execute(text(_EVENT_TIME))
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions() as db:
        meeting = Meeting(user_id=7, platform="google_meet", platform_specific_id="abc",
                          status="completed", data={"kept": 1})
        db.add(meeting)
        await db.flush()
        db.add_all([
            Transcription(meeting_id=meeting.id, segment_id="s1", start_time=0, end_time=2, text="old"),
            Transcription(meeting_id=meeting.id, segment_id="c1", start_time=1, end_time=1, text="link",
                          source="chat"),
        ])
        await db.commit()
    yield SqlAlchemyTranscriptStore(sessions), meeting.id
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


def segment(sid, **kw):
    return {"segment_id": sid, "start": 0.0, "end": 1.0, "text": "new", "language": "en",
            "source": "deferred", **kw}


async def texts(store, mid):
    return sorted(s["text"] for s in (await store.get_transcript_by_id(7, mid))["segments"])


async def run_of(store, mid):
    row = (await store.list_meetings(7, meeting_id=mid))[0]
    assert row["data"]["kept"] == 1
    return row["data"]["transcription_run"]


async def test_one_of_many_starts_takes_the_meeting(store_and_meeting):
    store, mid = store_and_meeting
    starts = await asyncio.gather(*(store.start_transcription_run(7, mid, lease_sec=60) for _ in range(5)))
    assert sorted(s.get("refused", "") for s in starts) == ["", *["already_running"] * 4]
    assert await store.start_transcription_run(8, mid, lease_sec=60) == {"refused": "not_found"}


async def test_replace_then_a_stale_run_writes_nothing(store_and_meeting):
    store, mid = store_and_meeting
    stale = (await store.start_transcription_run(7, mid, lease_sec=0))["run_id"]
    run = (await store.start_transcription_run(7, mid, lease_sec=60))["run_id"]
    assert not await store.replace_transcript(mid, stale, [segment("x")])
    assert await texts(store, mid) == ["link", "old"]
    assert await store.replace_transcript(mid, run, [segment("n1")])
    assert await texts(store, mid) == ["link", "new"]
    assert (await run_of(store, mid))["state"] == "done"


async def test_a_write_that_fails_keeps_the_old_rows(store_and_meeting):
    store, mid = store_and_meeting
    run = (await store.start_transcription_run(7, mid, lease_sec=60))["run_id"]
    with pytest.raises(Exception):
        await store.replace_transcript(mid, run, [segment("n1"), segment("n2", language="x" * 40)])
    assert await texts(store, mid) == ["link", "old"]
    await store.fail_transcription_run(mid, run, "interrupted")
    latest = await run_of(store, mid)
    assert (latest["state"], latest["reason"]) == ("failed", "interrupted")
