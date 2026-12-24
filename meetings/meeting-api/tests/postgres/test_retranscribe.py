"""The transcription run and the replacement over real Postgres: row lock, one transaction, chat kept.

Opt-in: set MEETING_API_TEST_DATABASE_URL to an EMPTY database (postgresql+asyncpg://...).
"""
from __future__ import annotations

import asyncio
import os
from datetime import datetime

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import create_async_engine

URL = os.getenv("MEETING_API_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="set MEETING_API_TEST_DATABASE_URL to an empty Postgres database")


@pytest.fixture
async def store_and_meeting():
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from vexa_meeting_api.outputs.transcripts.sql import SqlAlchemyTranscriptStore
    from vexa_meeting_api.meeting.tables.models import Base, Meeting, Transcription

    from tests.postgres.test_room_history import _EVENT_TIME

    engine = create_async_engine(URL)
    async with engine.begin() as conn:
        await conn.execute(text(_EVENT_TIME))
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions() as db:
        meeting = Meeting(user_id=7, platform="google_meet", platform_specific_id="abc",
                          status="completed", data={"kept": 1}, start_time=datetime(2026, 6, 20, 9))
        db.add(meeting)
        await db.flush()
        db.add_all([
            Transcription(meeting_id=meeting.id, segment_id="s1", start_time=0, end_time=2, text="old",
                          speaker="Ann", session_uid="u1"),
            Transcription(meeting_id=meeting.id, start_time=2, end_time=3, text="older"),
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


async def swap(store, mid, run_id, segments, **outcome):
    rows = (await store.speech_rows(mid))["rows"]
    return await store.replace_transcript(mid, run_id, segments, replaced=rows, outcome=outcome)


async def texts(store, mid):
    return sorted(s["text"] for s in (await store.get_transcript_by_id(7, mid))["segments"])


async def run_of(store, mid):
    row = (await store.list_meetings(7, meeting_id=mid))[0]
    assert row["data"]["kept"] == 1
    return row["data"]["transcription_run"]


async def refuse_the_text(words):
    """Let the database refuse a row with this text, as a write that fails half way."""
    engine = create_async_engine(URL)
    async with engine.begin() as conn:
        await conn.execute(text(f"ALTER TABLE transcriptions ADD CONSTRAINT refused_text CHECK (text <> '{words}')"))
    await engine.dispose()


async def test_one_of_many_starts_takes_the_meeting(store_and_meeting):
    store, mid = store_and_meeting
    starts = await asyncio.gather(*(store.start_transcription_run(7, mid, lease_sec=60) for _ in range(5)))
    assert sorted(s.get("refused", "") for s in starts) == ["", *["already_running"] * 4]
    assert await store.start_transcription_run(8, mid, lease_sec=60) == {"refused": "not_found"}


async def test_replace_then_a_stale_run_writes_nothing(store_and_meeting):
    store, mid = store_and_meeting
    stale = (await store.start_transcription_run(7, mid, lease_sec=0))["run_id"]
    run = (await store.start_transcription_run(7, mid, lease_sec=60))["run_id"]
    assert await swap(store, mid, stale, [segment("x")]) == "not_found"
    assert await store.replace_transcript(mid, run, [segment("x")], replaced=[], outcome={}) == "changed"
    assert await texts(store, mid) == ["link", "old", "older"]
    assert await swap(store, mid, run, [segment("n1", speaker="Bo")]) is None
    assert await texts(store, mid) == ["link", "new"]
    assert (await run_of(store, mid))["state"] == "done"


async def test_a_write_that_fails_keeps_the_old_rows(store_and_meeting):
    store, mid = store_and_meeting
    run = (await store.start_transcription_run(7, mid, lease_sec=60))["run_id"]
    await refuse_the_text("refused")
    with pytest.raises(IntegrityError):
        await swap(store, mid, run, [segment("n1"), segment("n2", text="refused")])
    assert await texts(store, mid) == ["link", "old", "older"]
    await store.fail_transcription_run(mid, run, "interrupted")
    latest = await run_of(store, mid)
    assert (latest["state"], latest["reason"]) == ("failed", "interrupted")


async def test_the_kept_rows_go_back_whole_and_the_erasure_takes_them(store_and_meeting):
    from vexa_meeting_api.outputs.recordings.fakes import InMemoryStorage
    from vexa_meeting_api.outputs.transcribe import PreviousTranscripts, delete_previous_transcripts, restore_transcript
    from vexa_meeting_api.outputs.transcribe.service import _swap

    store, mid = store_and_meeting
    before = await store.speech_rows(mid)
    assert before["started_at"] == datetime.fromisoformat("2026-06-20T09:00:00+00:00").timestamp()
    storage = InMemoryStorage()
    versions = PreviousTranscripts(storage, store.deleting)
    run = (await store.start_transcription_run(7, mid, lease_sec=60))["run_id"]
    await _swap(store, versions, 7, mid, run, before, [segment("n1", speaker="Bo")])
    assert (await store.speech_rows(mid))["rows"][0]["speaker"] == "Bo"
    await restore_transcript(store=store, versions=versions, user_id=7, meeting_id=mid)
    assert (await store.speech_rows(mid))["rows"] == before["rows"]
    assert len(storage.blobs) == 1

    await store.prepare_completed_artifact_deletion(7, mid)
    await delete_previous_transcripts(storage, user_id=7, meeting_id=mid)
    await store.finalize_completed_artifact_deletion(7, mid)
    assert not storage.blobs and (await store.speech_rows(mid)) == {**before, "rows": [], "run": {}}
