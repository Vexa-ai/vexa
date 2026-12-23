"""Transcript search over the REAL SQL (collector/adapters.py): whatever narrows the search, it answers
only from the caller's own meetings. Opt-in: MEETING_API_TEST_DATABASE_URL (an empty Postgres database)."""
from __future__ import annotations

import asyncio

from tests.postgres.test_room_history import _EVENT_TIME, URL, pytestmark  # noqa: F401 — the same opt-in

ROOM = "aaa-bbbb-ccc"


def test_search_never_answers_from_another_persons_transcripts():
    async def go():
        from sqlalchemy import text
        from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

        from vexa_meeting_api.outputs.transcripts.adapters import SqlAlchemyTranscriptStore
        from vexa_meeting_api.meeting.tables.models import Base, Meeting, Transcription

        engine = create_async_engine(URL)
        async with engine.begin() as c:
            await c.execute(text(_EVENT_TIME))
            await c.run_sync(Base.metadata.drop_all)
            await c.run_sync(Base.metadata.create_all)
        sf = async_sessionmaker(engine, expire_on_commit=False)

        async def meeting(user_id, said, **data):
            async with sf() as db:
                row = Meeting(user_id=user_id, platform="google_meet", platform_specific_id=ROOM,
                              status="completed", data=data)
                db.add(row)
                await db.flush()
                db.add(Transcription(meeting_id=row.id, segment_id="s", start_time=0, end_time=1,
                                     text=said, speaker="A", language="en"))
                await db.commit()
                return row.id

        mine = await meeting(1, "we agreed on the pineapple budget")
        # The other person sat in the same room; one of their meetings is shared with the caller.
        theirs = await meeting(2, "the pineapple contract is confidential")
        shared = await meeting(2, "pineapple again", transcript_viewers=[{"user_id": 1}])
        store = SqlAlchemyTranscriptStore(sf)
        try:
            async def found(user_id, **narrow):
                hits = await store.search_transcripts(user_id, narrow.pop("q", "pineapple"), **narrow)
                return sorted(h["meeting_db_id"] for h in hits)

            assert await found(1) == [mine]
            assert await found(1, native_meeting_id=ROOM, platform="google_meet") == [mine]
            assert await found(1, q='pineapple or confidential or "contract is"') == [mine]
            for other in (theirs, shared):
                assert await found(1, meeting_db_id=other) == []
            assert await found(2) == [theirs, shared]
            assert await found(3) == []
        finally:
            async with engine.begin() as c:
                await c.run_sync(Base.metadata.drop_all)
            await engine.dispose()

    asyncio.run(go())
