"""Deleting one recording locks only the meeting that holds it, over the REAL SQL. Opt-in:
MEETING_API_TEST_DATABASE_URL."""
from __future__ import annotations

import asyncio

from tests.postgres.test_status_write import pytestmark, with_repo  # noqa: F401 - the mark skips without a database


def _recording(rid: int) -> dict:
    return {"id": rid, "status": "completed", "media_files": []}


def test_a_recording_delete_does_not_wait_for_the_owners_other_meetings():
    async def scenario(repo, sessions):
        from vexa_meeting_api.meeting.tables.models import Meeting
        from vexa_meeting_api.outputs.recordings.sql import SqlAlchemyRecordingRepo

        ids = []
        for native, rid in (("a", 11), ("b", 22)):
            row = await repo.create_meeting(user_id=5, platform="google_meet", native_meeting_id=native, data={})
            async with sessions() as db:
                meeting = await db.get(Meeting, row["id"])
                meeting.status, meeting.data = "completed", {"recordings": [_recording(rid)]}
                await db.commit()
            ids.append(row["id"])

        recordings = SqlAlchemyRecordingRepo(sessions)
        async with sessions() as db:                       # a chunk upload holds the other meeting's row
            await db.get(Meeting, ids[1], with_for_update=True)
            prepared = await asyncio.wait_for(recordings.prepare_recording_deletion(5, 11), 5)
            await db.commit()
        assert prepared["deletion_pending"] is True and prepared["meeting_id"] == ids[0]

        both = await asyncio.wait_for(asyncio.gather(
            recordings.prepare_recording_deletion(5, 11), recordings.prepare_recording_deletion(5, 22)), 10)
        assert [p["meeting_id"] for p in both] == ids
        assert await recordings.prepare_recording_deletion(6, 11) is None, "another owner finds nothing"

    with_repo(scenario)
