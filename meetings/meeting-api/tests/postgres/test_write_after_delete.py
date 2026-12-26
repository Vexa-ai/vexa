"""A transcript write that runs while the meeting's transcript is deleted writes nothing back, over the REAL
SQL. Opt-in: MEETING_API_TEST_DATABASE_URL."""
from __future__ import annotations

import asyncio

from tests.postgres.test_status_write import pytestmark, with_repo  # noqa: F401 - the mark skips without a database

OWNER = 4
SEGMENT = {"segment_id": "s1", "start": 1.0, "end": 2.0, "text": "words", "language": "en", "completed": True}


async def _waiting(sessions, count: int) -> None:
    """Until ``count`` other connections of this test's database wait on a lock."""
    from sqlalchemy import text

    for _ in range(200):
        async with sessions() as db:
            waiting = (await db.execute(text(
                "SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock'"
                " AND datname = current_database() AND pid <> pg_backend_pid()"
            ))).scalar()
        if waiting >= count:
            return
        await asyncio.sleep(0.05)
    raise AssertionError(f"{count} lock waits never showed")


def test_a_write_queued_behind_the_delete_writes_no_row_back():
    async def scenario(repo, sessions):
        from sqlalchemy import func, select

        from vexa_meeting_api.meeting.tables.models import Meeting, Transcription
        from vexa_meeting_api.outputs.transcripts.sql import SqlAlchemyTranscriptStore

        row = await repo.create_meeting(user_id=OWNER, platform="google_meet", native_meeting_id="m", data={})
        mid = row["id"]
        async with sessions() as db:
            meeting = await db.get(Meeting, mid)
            meeting.status = "completed"
            await db.commit()
        deleting, writing = SqlAlchemyTranscriptStore(sessions), SqlAlchemyTranscriptStore(sessions)
        await writing.upsert_segments(mid, [SEGMENT])

        async with sessions() as holder:                  # holds the row so both start waiting in order
            await holder.get(Meeting, mid, with_for_update=True)
            delete = asyncio.create_task(deleting.finalize_completed_artifact_deletion(OWNER, mid))
            await _waiting(sessions, 1)
            write = asyncio.create_task(writing.upsert_segments(mid, [{**SEGMENT, "segment_id": "s2", "text": "more words"}]))
            await _waiting(sessions, 2)
            await holder.commit()
        assert await asyncio.wait_for(delete, 10) is True
        written = await asyncio.wait_for(write, 10)

        async with sessions() as db:
            left = (await db.execute(
                select(func.count()).select_from(Transcription).where(Transcription.meeting_id == mid))).scalar()
        assert left == 0, "the deleted transcript was written back"
        assert written is False, "the write finds the deletion and says it wrote nothing"
        assert await writing.upsert_segments(mid, [SEGMENT]) is False, "and nothing later"

    with_repo(scenario)


def test_a_write_that_comes_first_is_deleted_with_the_rest(monkeypatch):
    async def scenario(repo, sessions):
        from sqlalchemy import func, select

        from vexa_meeting_api.meeting.tables.models import Meeting, Transcription
        from vexa_meeting_api.outputs.transcripts import sql as transcripts_sql
        from vexa_meeting_api.outputs.transcripts.sql import SqlAlchemyTranscriptStore

        row = await repo.create_meeting(user_id=OWNER, platform="google_meet", native_meeting_id="m", data={})
        mid = row["id"]
        async with sessions() as db:
            meeting = await db.get(Meeting, mid)
            meeting.status = "completed"
            await db.commit()
        deleting, writing = SqlAlchemyTranscriptStore(sessions), SqlAlchemyTranscriptStore(sessions)

        written, commit = asyncio.Event(), asyncio.Event()
        write_rows = transcripts_sql.write_segment_rows

        async def write_then_hold(db, rows):              # the write has its rows in, not yet committed
            await write_rows(db, rows)
            written.set()
            await commit.wait()

        monkeypatch.setattr(transcripts_sql, "write_segment_rows", write_then_hold)
        write = asyncio.create_task(writing.upsert_segments(mid, [SEGMENT]))
        await asyncio.wait_for(written.wait(), 10)
        delete = asyncio.create_task(deleting.finalize_completed_artifact_deletion(OWNER, mid))
        await _waiting(sessions, 1)                        # the delete waits for the write's lock
        commit.set()
        assert await asyncio.wait_for(write, 10) is True
        assert await asyncio.wait_for(delete, 10) is True

        async with sessions() as db:
            left = (await db.execute(
                select(func.count()).select_from(Transcription).where(Transcription.meeting_id == mid))).scalar()
        assert left == 0, "the write that came first is deleted with the rest"

    with_repo(scenario)
