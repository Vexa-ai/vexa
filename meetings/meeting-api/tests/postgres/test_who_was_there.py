"""Who was at a meeting, on the meeting row itself: joined over the runs of a continued meeting, gone with the
meeting, and not brought back by what the ended run still writes. Opt-in: MEETING_API_TEST_DATABASE_URL."""
from __future__ import annotations

import asyncio
import json
import os

import pytest

from tests.postgres.test_room_history import _EVENT_TIME

URL = os.getenv("MEETING_API_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="set MEETING_API_TEST_DATABASE_URL to an empty Postgres database")
OWNER = 7


def _run(first_key: int, day_time: str, *names: str) -> dict:
    return {"schema_version": 1, "truncated": False, "participants_dropped": 0, "speaker_events_dropped": 0,
            "speaker_events": [],
            "participants": [{"participant_key": f"p_{first_key + i:024x}", "display_name": name,
                              "identity_quality": "ephemeral", "first_seen_at": f"2026-07-28T{day_time}:00.000Z",
                              "last_seen_at": f"2026-07-28T{day_time}:30.000Z"} for i, name in enumerate(names)]}


def test_the_row_keeps_everybody_of_every_run_until_the_meeting_is_deleted():
    async def go():
        from sqlalchemy import text
        from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

        from vexa_meeting_api.bots.spawn.sql.meeting_repo import SqlAlchemyMeetingRepo
        from vexa_meeting_api.meeting.tables.models import Base, Meeting
        from vexa_meeting_api.outputs.transcripts.sql import SqlAlchemyTranscriptStore

        engine = create_async_engine(URL)
        async with engine.begin() as c:
            await c.execute(text(_EVENT_TIME))
            await c.run_sync(Base.metadata.drop_all)
            await c.run_sync(Base.metadata.create_all)
        sf = async_sessionmaker(engine, expire_on_commit=False)
        repo, store = SqlAlchemyMeetingRepo(sf), SqlAlchemyTranscriptStore(sf)
        row = await repo.create_meeting(user_id=OWNER, platform="teams", native_meeting_id="room", data={})

        async def ended(session: str, context: dict) -> None:
            for _ in range(3):   # an end is written in several steps
                await repo.update_meeting_status(
                    session_uid=session, status="completed",
                    data={"retained_context": context, "bot_logs": ["observing Alice"], "recordings": [{"id": 1}]})

        async def stored() -> dict:
            async with sf() as db:
                return dict((await db.get(Meeting, row["id"])).data)

        await repo.create_session(meeting_id=row["id"], session_uid="run-1")
        await repo.create_session(meeting_id=row["id"], session_uid="run-2")
        await ended("run-1", _run(1, "10:00", "Alice", "Left Early"))
        await ended("run-2", _run(9, "11:00", "Alice", "Joined Late"))
        people = (await stored())["retained_context"]["participants"]
        assert [p["display_name"] for p in people] == ["Alice", "Left Early", "Joined Late"]

        assert await store.finalize_completed_artifact_deletion(OWNER, row["id"]) is True
        await ended("run-2", _run(9, "11:00", "Alice", "Joined Late"))
        data = await stored()
        assert "Alice" not in json.dumps(data) and "recordings" not in data
        assert data["artifact_deletion"]["state"] == "completed"
        await engine.dispose()

    asyncio.run(go())
