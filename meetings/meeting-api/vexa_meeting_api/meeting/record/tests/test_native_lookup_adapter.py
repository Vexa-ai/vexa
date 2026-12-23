"""The production lookup behind ``?meeting_id=`` asks for this person's meetings on this link, all of them (#1722)."""
from contextlib import asynccontextmanager
from datetime import datetime
from types import SimpleNamespace

import pytest

pytest.importorskip("sqlalchemy")
from sqlalchemy.dialects import postgresql  # noqa: E402

from vexa_meeting_api.outputs.transcripts.adapters import SqlAlchemyTranscriptStore  # noqa: E402


@pytest.mark.asyncio
async def test_the_lookup_is_scoped_to_the_owner_and_the_link():
    seen = []

    class Db:
        async def execute(self, query):
            seen.append(query.compile(dialect=postgresql.dialect()))
            return SimpleNamespace(all=lambda: [
                SimpleNamespace(id=2, status="completed", created_at=datetime(2026, 1, 2))])

    @asynccontextmanager
    async def session():
        yield Db()

    rows = await SqlAlchemyTranscriptStore(session).find_owned_native_meetings(7, "google_meet", "room")
    assert rows == [{"id": 2, "status": "completed", "created_at": "2026-01-02T00:00:00"}]
    sql = str(seen[0])
    assert {7, "google_meet", "room"} <= set(seen[0].params.values())
    for clause in ("meetings.user_id =", "meetings.platform =", "meetings.platform_specific_id =",
                   "ORDER BY meetings.created_at DESC, meetings.id DESC"):
        assert clause in sql
    assert "LIMIT" not in sql
