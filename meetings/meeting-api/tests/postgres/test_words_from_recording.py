"""Words from the recording, on the real database: the step that fills missing words and a transcription on request
never both store, and a transcript of an earlier run stops nothing. Opt-in: MEETING_API_TEST_DATABASE_URL."""
from __future__ import annotations

import asyncio
import os
from datetime import datetime, timedelta, timezone

import pytest

from tests.postgres.test_room_history import _EVENT_TIME

URL = os.getenv("MEETING_API_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="set MEETING_API_TEST_DATABASE_URL to an empty Postgres database")


def _row(source: str, start: float) -> dict:
    return {"segment_id": f"{source}:1", "start": start, "end": start + 5, "text": source, "source": source}


async def _with_meeting(check):
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from vexa_meeting_api.meeting.tables.models import Base, Meeting
    from vexa_meeting_api.outputs.transcripts.sql import SqlAlchemyTranscriptStore

    engine = create_async_engine(URL, pool_size=10)
    async with engine.begin() as c:
        await c.execute(text(_EVENT_TIME))
        await c.run_sync(Base.metadata.drop_all)
        await c.run_sync(Base.metadata.create_all)
        await c.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_transcription_meeting_segment ON transcriptions "
                             "(meeting_id, segment_id) WHERE segment_id IS NOT NULL"))
    sf = async_sessionmaker(engine, expire_on_commit=False)
    now = datetime.now(timezone.utc)
    start = now.timestamp() - 600
    gaps = [{"start": start, "end": start + 5, "speaker": "Ann", "reason": "refused"}]

    async def meeting() -> int:
        async with sf() as db:
            row = Meeting(user_id=7, platform="google_meet", platform_specific_id="room", status="completed",
                          end_time=now.replace(tzinfo=None),
                          data={"transcript_gaps": gaps, "recordings": [{"id": 1}], "transcription_provider": "vexa"})
            db.add(row)
            await db.commit()
            return row.id
    try:
        await check(SqlAlchemyTranscriptStore(sf), sf, meeting, now, start)
    finally:
        await engine.dispose()


async def _sources(store, mid) -> list:
    return sorted(r["source"] for r in (await store.speech_rows(mid))["rows"])


def _fill(store, mid, run, start):
    return store.save_gap_fill(mid, run["run_id"], {"done": True}, rows=[_row("recording", start)], gaps=[], heard_in=[1])


def test_only_one_of_two_writers_at_the_same_moment_stores_its_words():
    async def check(store, sf, meeting, now, start):
        for i in range(30):
            mid = await meeting()
            run = await store.start_gap_fill(mid, now, lease_sec=720)

            async def fill():
                await asyncio.sleep(0.002 * (i % 3))
                return await _fill(store, mid, run, start)

            async def asked():
                held = await store.start_transcription_run(7, mid, lease_sec=720, counted=False)
                await asyncio.sleep(0.002 * (i // 3 % 3))
                return await store.replace_transcript(mid, held["run_id"], [_row("deferred", 1.0)],
                                                      replaced=[], outcome={})

            filled, refused = await asyncio.gather(fill(), asked())
            assert await _sources(store, mid) == (["recording"] if filled else ["deferred"])
            assert refused == ("changed" if filled else None)

    asyncio.run(_with_meeting(check))


def test_a_fill_stored_before_the_transcription_starts_keeps_its_words():
    async def check(store, sf, meeting, now, start):
        mid = await meeting()
        run = await store.start_gap_fill(mid, now, lease_sec=720)
        assert await _fill(store, mid, run, start)
        held = await store.start_transcription_run(7, mid, lease_sec=720, counted=False)
        assert await store.replace_transcript(mid, held["run_id"], [_row("deferred", 1.0)], replaced=[],
                                              outcome={}) == "changed"
        assert await _sources(store, mid) == ["recording"]

    asyncio.run(_with_meeting(check))


def test_a_transcription_started_before_the_fill_stores_keeps_its_words():
    async def check(store, sf, meeting, now, start):
        mid = await meeting()
        run = await store.start_gap_fill(mid, now, lease_sec=720)
        held = await store.start_transcription_run(7, mid, lease_sec=720, counted=False)
        assert not await _fill(store, mid, run, start)
        assert await store.replace_transcript(mid, held["run_id"], [_row("deferred", 1.0)], replaced=[],
                                              outcome={}) is None
        assert await _sources(store, mid) == ["deferred"]

    asyncio.run(_with_meeting(check))


def test_a_transcript_of_an_earlier_run_stops_no_filling_and_a_later_one_does():
    async def check(store, sf, meeting, now, start):
        from sqlalchemy import text

        for age, expected in ((timedelta(hours=1), ["deferred", "recording"]), (timedelta(minutes=1), ["deferred"])):
            mid = await meeting()
            await store.upsert_segments(mid, [_row("deferred", 1.0)])
            async with sf() as db:
                await db.execute(text("UPDATE transcriptions SET created_at = :at WHERE meeting_id = :mid"),
                                 {"at": (now - age).replace(tzinfo=None), "mid": mid})
                await db.commit()
            assert await store.transcribed_since(mid, start) is (len(expected) == 1)
            run = await store.start_gap_fill(mid, now, lease_sec=720)
            assert await _fill(store, mid, run, start) is (len(expected) == 2)
            assert await _sources(store, mid) == expected

    asyncio.run(_with_meeting(check))


def test_a_deleted_meeting_gets_no_transcription():
    async def check(store, sf, meeting, now, start):
        from sqlalchemy import text

        mid = await meeting()
        async with sf() as db:
            await db.execute(text("UPDATE meetings SET data = jsonb_build_object('artifact_deletion', "
                                  "jsonb_build_object('state', 'running')) WHERE id = :mid"), {"mid": mid})
            await db.commit()
        assert await store.start_transcription_run(7, mid, lease_sec=720, counted=False) == {"refused": "not_found"}
        assert await store.start_transcription_run(7, mid + 1, lease_sec=720, counted=False) == {"refused": "not_found"}
        assert await _sources(store, mid) == []

    asyncio.run(_with_meeting(check))


async def _set(sf, mid, key: str, value) -> None:
    from sqlalchemy import text

    async with sf() as db:
        await db.execute(text("UPDATE meetings SET data = data || jsonb_build_object(CAST(:key AS text), "
                              "CAST(:value AS jsonb)) WHERE id = :mid"),
                         {"key": key, "value": value, "mid": mid})
        await db.commit()


@pytest.mark.parametrize("key, value", [("speakers_erased", '[{"at": "2027-01-15T09:00:00Z", "segments": 1}]'),
                                        ("refused_speakers", '["Ann"]')])
def test_a_meeting_with_somebody_left_out_gets_no_words_from_the_recording(key, value):
    """The recording still has their voice, and its words carry no name: an erase by name would leave them."""
    async def check(store, sf, meeting, now, start):
        mid = await meeting()
        await _set(sf, mid, key, value)
        assert mid not in [m["id"] for m in await store.meetings_with_gaps(now - timedelta(days=1), now)]
        assert await store.start_gap_fill(mid, now, lease_sec=720) is None
        assert await _sources(store, mid) == []

    asyncio.run(_with_meeting(check))


@pytest.mark.parametrize("key, value", [("speakers_erased", '[{"at": "2027-01-15T09:00:00Z", "segments": 1}]'),
                                        ("refused_speakers", '["Ann"]')])
def test_a_step_at_work_when_somebody_is_left_out_stores_nothing(key, value):
    async def check(store, sf, meeting, now, start):
        mid = await meeting()
        run = await store.start_gap_fill(mid, now, lease_sec=720)
        assert run is not None
        await _set(sf, mid, key, value)          # the erase, or the person's no, commits while the step works
        assert not await _fill(store, mid, run, start)
        assert await _sources(store, mid) == []

    asyncio.run(_with_meeting(check))


def test_a_transcription_at_work_when_somebody_asks_to_be_left_out_stores_nothing():
    async def check(store, sf, meeting, now, start):
        mid = await meeting()
        held = await store.start_transcription_run(7, mid, lease_sec=720, counted=False)
        await _set(sf, mid, "refused_speakers", '["Ann"]')
        assert await store.replace_transcript(mid, held["run_id"], [_row("deferred", 1.0)], replaced=[],
                                              outcome={}) == "speaker_refused"
        assert await _sources(store, mid) == []
        assert await store.start_transcription_run(7, mid, lease_sec=720, counted=False) == {"refused": "speaker_refused"}

    asyncio.run(_with_meeting(check))
