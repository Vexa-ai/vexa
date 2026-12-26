"""What the service reads of a finished call to judge its raw copy, over a real Postgres."""
from __future__ import annotations

from tests.postgres.test_legal_hold import db, pytestmark  # noqa: F401 (the fixture and its skip)
from vexa_meeting_api.outputs.recordings.sql import SqlAlchemyRecordingRepo


async def test_only_the_newest_bot_of_a_call_that_is_over_is_told(db):  # noqa: F811
    repo = SqlAlchemyRecordingRepo(db._session_factory)
    mid = await db.meeting(status="completed", completion_reason="stopped")
    for uid in ("first-bot", "second-bot"):
        await db.sql("INSERT INTO meeting_sessions (meeting_id, session_uid, session_start_time) "
                     "VALUES (:m, :u, now())", m=mid, u=uid)
    end = await repo.how_it_ended("second-bot")
    assert end["status"] == "completed" and end["data"]["completion_reason"] == "stopped" and end["words"] is True
    assert await repo.how_it_ended("first-bot") is None and await repo.how_it_ended("unknown") is None
    await db.sql("DELETE FROM transcriptions WHERE meeting_id = :m", m=mid)
    assert (await repo.how_it_ended("second-bot"))["words"] is False
    await db.sql("UPDATE meetings SET status = 'active' WHERE id = :m", m=mid)
    assert await repo.how_it_ended("second-bot") is None
