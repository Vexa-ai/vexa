"""Which deletions the retry pass finishes, over the REAL SQL: an ended meeting deleted while its bot ran and
not deleted yet. Opt-in: MEETING_API_TEST_DATABASE_URL."""
from __future__ import annotations

from datetime import datetime

from tests.postgres.test_status_write import pytestmark, with_repo  # noqa: F401 - the mark skips without a database

ASKED = {"delete_when_ended": {"requested_at": "2026-12-24T10:00:00Z"}}


def test_only_ended_meetings_whose_asked_deletion_is_not_done_are_left():
    async def scenario(repo, sessions):
        from vexa_meeting_api.meeting.tables.models import Meeting
        from vexa_meeting_api.outputs.transcripts.sql import SqlAlchemyTranscriptStore

        rows = {
            "failed_try": ("completed", {**ASKED, "artifact_deletion": {"state": "pending"}}),
            "stop_ended": ("failed", dict(ASKED)),
            "done": ("completed", {**ASKED, "artifact_deletion": {"state": "completed"}}),
            "running": ("active", dict(ASKED)),
            "not_asked": ("completed", {}),
            "just_ended": ("completed", dict(ASKED)),
            "held": ("completed", {"delete_when_ended": {**ASKED["delete_when_ended"], "waits_for_hold": True}}),
        }
        ids = {}
        for name, (status, data) in rows.items():
            row = await repo.create_meeting(user_id=3, platform="google_meet", native_meeting_id=name, data={})
            async with sessions() as db:
                meeting = await db.get(Meeting, row["id"])
                meeting.status, meeting.data = status, data
                if name != "just_ended":
                    meeting.updated_at = datetime(2026, 1, 1)
                await db.commit()
            ids[name] = row["id"]

        left = await SqlAlchemyTranscriptStore(sessions).deferred_deletes_left()
        assert left == [(3, ids["failed_try"]), (3, ids["stop_ended"])]

    with_repo(scenario)
