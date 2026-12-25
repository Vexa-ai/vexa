"""Reading the recordings of a meeting row that is gone answers an empty list, as the in-memory repository
does, over the REAL SQL. Opt-in: MEETING_API_TEST_DATABASE_URL."""
from __future__ import annotations

from tests.postgres.test_status_write import pytestmark, with_repo  # noqa: F401 - the mark skips without a database


def test_the_recordings_of_a_missing_meeting_are_none():
    async def scenario(_repo, sessions):
        from vexa_meeting_api.outputs.recordings.fakes import InMemoryRecordingRepo
        from vexa_meeting_api.outputs.recordings.sql import SqlAlchemyRecordingRepo

        assert await SqlAlchemyRecordingRepo(sessions).get_recordings(424242) == []
        assert await InMemoryRecordingRepo().get_recordings(424242) == []

    with_repo(scenario)
