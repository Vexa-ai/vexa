"""Voices of a recording from one microphone over real Postgres: labels, the «no», and nothing of a voice in a table.

Opt-in: set MEETING_API_TEST_DATABASE_URL to an EMPTY database (postgresql+asyncpg://...).
"""
from __future__ import annotations

import os
from datetime import datetime, timezone

import pytest

URL = os.getenv("MEETING_API_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="set MEETING_API_TEST_DATABASE_URL to an empty Postgres database")

#: Times only the separator's answer holds.
PIECES = [{"start": 0.1173, "end": 4.1337, "voice": 1}, {"start": 4.1771, "end": 9.9713, "voice": 2},
          {"start": 8.0317, "end": 9.9131, "voice": 1}]


class Separator:
    def __init__(self, gate=None):
        self.gate = gate

    async def pieces(self, master):
        if self.gate:
            await self.gate()
        return PIECES


async def one_master(meeting_id):
    yield 0.0, None, b"RIFF"


@pytest.fixture
async def db():
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from vexa_meeting_api.meeting.tables.models import Base, Meeting, Transcription
    from vexa_meeting_api.outputs.transcripts.sql import SqlAlchemyTranscriptStore

    from tests.postgres.test_room_history import _EVENT_TIME

    engine = create_async_engine(URL)
    async with engine.begin() as conn:
        await conn.execute(text(_EVENT_TIME))
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions() as s:
        meeting = Meeting(user_id=7, platform="voice_note", platform_specific_id="n1", status="completed",
                          data={"kept": 1, "voice_note": {"in_person": "in-person.v1"}}, start_time=datetime.now(timezone.utc).replace(tzinfo=None),
                          end_time=datetime.now(timezone.utc).replace(tzinfo=None))
        s.add(meeting)
        await s.flush()
        s.add_all([
            Transcription(meeting_id=meeting.id, segment_id="a", start_time=0, end_time=4, text="hello there",
                          speaker="Phone", session_uid="u1"),
            Transcription(meeting_id=meeting.id, segment_id="b", start_time=4, end_time=8, text="how are you",
                          speaker="Phone", session_uid="u1"),
            Transcription(meeting_id=meeting.id, segment_id="c", start_time=8, end_time=10, text="both",
                          speaker="Phone", session_uid="u1"),
            Transcription(meeting_id=meeting.id, segment_id="k", start_time=1, end_time=1, text="link",
                          source="chat"),
        ])
        await s.commit()
    yield SqlAlchemyTranscriptStore(sessions), meeting.id, engine
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


async def rows(engine, mid):
    from sqlalchemy import text

    async with engine.connect() as c:
        got = (await c.execute(text("SELECT segment_id, text, start_time, end_time, speaker FROM transcriptions "
                                    "WHERE meeting_id = :m ORDER BY segment_id"), {"m": mid})).all()
    return {r.segment_id: (r.text, r.start_time, r.end_time, r.speaker) for r in got}


async def every_table_as_text(engine) -> str:
    from sqlalchemy import text

    async with engine.connect() as c:
        names = (await c.execute(text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'"))).scalars().all()
        dump = []
        for n in names:
            dump += [str(tuple(r)) for r in (await c.execute(text(f'SELECT * FROM "{n}"'))).all()]
    return "\n".join(dump)


async def label(store, mid, gate=None):
    from vexa_meeting_api.outputs.transcribe.voices import make_labels

    async def on(user_id):
        return True

    return await make_labels(store=store, separator=Separator(gate), every_master=one_master, switch=on,
                             user_id=7, meeting_id=mid)


async def test_labels_change_speakers_only_and_no_voice_data_reaches_a_table(db):
    store, mid, engine = db
    before = await rows(engine, mid)
    result = await label(store, mid)
    assert (result["voices"], result["lines_labelled"], result["two_at_once"]) == (2, 3, 1)
    after = await rows(engine, mid)
    assert {k: v[3] for k, v in after.items()} == {"a": "Voice 1", "b": "Voice 2", "c": "Voice 1 and Voice 2", "k": None}
    segs = {s["segment_id"]: s for s in (await store.get_transcript_by_id(7, mid))["segments"]}
    assert (segs["a"]["speaker_key"], segs["c"]["speaker_key"]) == ("voice:1", "voice:both")
    assert {k: v[:3] for k, v in after.items()} == {k: v[:3] for k, v in before.items()}
    dump = await every_table_as_text(engine)
    for p in PIECES:
        assert str(p["start"]) not in dump and str(p["end"]) not in dump


async def test_one_no_removes_the_labels_at_once(db):
    from vexa_meeting_api.outputs.transcribe.voices import refuse_voices, rename_voice

    store, mid, engine = db
    await label(store, mid)
    await rename_voice(store=store, user_id=7, meeting_id=mid, voice="1", name="Anna")
    assert {k: v[3] for k, v in (await rows(engine, mid)).items()}["a"] == "Anna"
    assert await store.refuse_voices(8, mid) is None
    done = await refuse_voices(store=store, user_id=7, meeting_id=mid)
    assert done["lines_restored"] == 3
    assert {k: v[3] for k, v in (await rows(engine, mid)).items()} == {"a": "Phone", "b": "Phone", "c": "Phone",
                                                                       "k": None}
    row = (await store.list_meetings(7, meeting_id=mid))[0]
    assert row["data"]["voices"]["state"] == "withdrawn" and row["data"]["kept"] == 1
    assert "voices_lines" not in row["data"]
    segs = (await store.get_transcript_by_id(7, mid))["segments"]
    assert not any("speaker_key" in s for s in segs)


async def test_a_run_that_started_before_the_no_writes_nothing(db):
    from sqlalchemy import text

    from vexa_meeting_api.outputs.transcribe import TranscribeFault

    store, mid, engine = db

    async def meanwhile():
        assert (await store.refuse_voices(7, mid))["lines_restored"] == 0
        assert (await store.note_voices(mid, "working")) is False
        # the process that took the «no» runs behind the one that started the run
        async with engine.begin() as conn:
            await conn.execute(text("UPDATE meetings SET data = jsonb_set(data, '{voices,at}', "
                                    "'\"2000-01-01T00:00:00Z\"') WHERE id = :id"), {"id": mid})

    with pytest.raises(TranscribeFault) as e:
        await label(store, mid, gate=meanwhile)
    assert e.value.kind == "withdrawn"
    assert {v[3] for v in (await rows(engine, mid)).values()} == {"Phone", None}
