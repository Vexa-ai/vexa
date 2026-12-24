"""The meetings that hold a recording id, over the REAL SQL, whoever owns them. Opt-in:
MEETING_API_TEST_DATABASE_URL."""
from __future__ import annotations

from tests.postgres.test_status_write import pytestmark, with_repo  # noqa: F401 - the mark skips without a database


def test_only_the_meeting_holding_the_id_is_answered():
    async def scenario(repo, sessions):
        from vexa_meeting_api.meeting.tables.models import Meeting
        from vexa_meeting_api.outputs.recordings.sql import SqlAlchemyRecordingRepo

        ids = {}
        for user, native, rid in ((5, "a", 11), (6, "b", 22)):
            row = await repo.create_meeting(user_id=user, platform="google_meet", native_meeting_id=native, data={})
            async with sessions() as db:
                meeting = await db.get(Meeting, row["id"])
                meeting.data = {"recordings": [{"id": rid, "media_files": []}, {"id": rid + 1}]}
                await db.commit()
            ids[rid] = row["id"]

        holders = await SqlAlchemyRecordingRepo(sessions).recording_holders(22)
        assert holders == [{"meeting_id": ids[22], "user_id": 6, "recording": {"id": 22, "media_files": []}}]
        assert await SqlAlchemyRecordingRepo(sessions).recording_holders(99) == []

    with_repo(scenario)
