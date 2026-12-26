"""The read log's rows on a real Postgres: the table and triggers identity makes, the statements this service runs."""
from __future__ import annotations

import importlib.util
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from doubles.places import MEETINGS
from doubles.postgres import pg_schema, pg_store, requires_pg  # noqa: F401 — fixtures

pytestmark = requires_pg
NOW = datetime.now(timezone.utc)


def _identity(name):
    """A file of identity's schema, read by its path: this service does not depend on that package."""
    spec = importlib.util.spec_from_file_location(
        f"identity_{name}", MEETINGS / "identity" / "vexa_identity" / "schema" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
async def rows(pg_store):  # noqa: F811
    from sqlalchemy import text

    from vexa_meeting_api.machinery.read_log.sql import SqlReadRows

    _, sessions = pg_store
    guard, table = _identity("read_log_guard"), _identity("models").Base.metadata.tables["read_log"]
    async with sessions() as db:
        await db.execute(text("DROP TABLE IF EXISTS read_log"))
        await db.execute(text(guard.READ_LOG_FUNCTION))
        await db.run_sync(lambda s: table.create(s.connection()))
        for made in guard.READ_LOG_TRIGGERS.values():
            await db.execute(text(made))
        await db.execute(text("INSERT INTO meetings (id, user_id, platform, status, data) VALUES "
                              "(1, 7, 'zoom', 'completed', '{\"workspace_id\": \"w1\"}'), "
                              "(2, 8, 'zoom', 'completed', '{}')"))
        await db.commit()
    yield SqlReadRows(sessions)


def _row(meeting, *, reader=7, behalf=None, ago=0, keep=None):
    return {"id": uuid.uuid4().hex, "read_at": NOW - timedelta(hours=ago), "reader_id": reader,
            "on_behalf_of": behalf, "credential": "key", "key_id": 3, "action": "transcript",
            "meeting_id": meeting, "recording_id": 2**40, "keep_until": keep}


async def test_a_row_gets_its_meetings_owner_and_workspace_and_is_added_once(rows):
    row, gone = _row(1), _row(99, ago=1)
    await rows.add([row, gone])
    await rows.add([row])
    first, second = await rows.search()
    assert first == {**row, "owner_id": 7, "workspace_id": "w1"}
    assert (second["meeting_id"], second["owner_id"], second["workspace_id"]) == (99, None, None)


async def test_the_search_narrows_and_pages(rows):
    made = [_row(1), _row(2, reader=8, ago=1), _row(1, reader=9, behalf=8, ago=2), _row(2, reader=8, ago=2)]
    await rows.add(made)

    async def ids(**asked):
        return {r["id"] for r in await rows.search(**asked)}

    assert await ids(meeting_id=1) == {made[0]["id"], made[2]["id"]}
    assert await ids(person=8) == {r["id"] for r in made[1:]}
    assert await ids(workspace_id="w1") == {made[0]["id"], made[2]["id"]}
    assert await ids(since=made[1]["read_at"], until=made[0]["read_at"]) == {made[1]["id"]}
    seen, before = [], None
    while page := await rows.search(before=before, limit=1):
        seen.append(page[0]["id"])
        before = (page[0]["read_at"], page[0]["id"])
    assert len(seen) == len(set(seen)) == 4


async def test_the_expiry_removes_only_rows_past_their_age(rows):
    past, coming, never = (_row(1, keep=NOW - timedelta(hours=1)), _row(1, keep=NOW + timedelta(days=1)), _row(1))
    await rows.add([past, coming, never])
    assert await rows.remove_expired() == 1
    assert {r["id"] for r in await rows.search()} == {coming["id"], never["id"]}
    assert await rows.remove_expired() == 0


async def test_the_services_own_login_cannot_change_a_row(rows, pg_store):  # noqa: F811
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError

    await rows.add([_row(1)])
    for statement in ("UPDATE read_log SET reader_id = 1", "DELETE FROM read_log", "TRUNCATE read_log"):
        async with pg_store[1]() as db:
            with pytest.raises(DBAPIError, match="never changed"):
                await db.execute(text(statement))
    assert len(await rows.search()) == 1
