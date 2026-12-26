"""Holds and ages over a real Postgres: the locked deletions, the locks between them, the queries of the sweep."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from tests.postgres.test_room_history import _EVENT_TIME, URL, pytestmark  # noqa: F401 — skips without a database
from vexa_meeting_api.meeting.retention.hold import LegalHoldActive, LegalHoldUnreadable

USER, NOW = 7, datetime(2027, 1, 1, tzinfo=timezone.utc)
HOLDS = [("meeting", None), ("account", str(USER)), ("workspace", "w1")]
every_hold = pytest.mark.parametrize("scope,target", HOLDS)


@pytest.fixture
async def db():
    """The store, and the holds and ages, over fresh tables with the functions and the trigger."""
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from vexa_meeting_api.meeting.retention.sql import SqlRetention
    from vexa_meeting_api.meeting.tables.models import Base
    from vexa_meeting_api.outputs.transcripts.sql import SqlAlchemyTranscriptStore

    class Db(SqlRetention):
        def __init__(self, engine):
            self._session_factory = async_sessionmaker(engine, expire_on_commit=False)
            self.store = SqlAlchemyTranscriptStore(self._session_factory)

        async def sql(self, statement, **values):
            async with self._session_factory() as s:
                done = await s.execute(text(statement), values)
                rows = done.all() if done.returns_rows else []
                await s.commit()
                return rows

        async def meeting(self, status="completed", *, user=USER, days_ago=90, workspace="w1", ended=True, **data):
            import json

            at = (NOW - timedelta(days=days_ago)).replace(tzinfo=None)
            mid = (await self.sql(
                "INSERT INTO meetings (user_id, platform, platform_specific_id, status, start_time, end_time, data) "
                "VALUES (:u, 'google_meet', 'r' || nextval('meetings_id_seq'), :s, :at, :end, CAST(:d AS jsonb)) "
                "RETURNING id", u=user, s=status, at=at, end=at if ended else None,
                d=json.dumps({**({"workspace_id": workspace} if workspace else {}), **data})))[0][0]
            await self.sql("INSERT INTO transcriptions (meeting_id, start_time, end_time, text, segment_id) "
                           "VALUES (:m, 0, 1, 'said', 's1')", m=mid)
            return mid

        async def words(self, mid):
            return (await self.sql("SELECT count(*) FROM transcriptions WHERE meeting_id = :m", m=mid))[0][0]

        async def hold(self, scope, target):
            return await self.place_hold(scope, str(target), reason="case", placed_by=1, placed_as="operator")

    engine = create_async_engine(URL)
    async with engine.begin() as conn:
        await conn.execute(text(_EVENT_TIME))
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    try:
        yield Db(engine)
    finally:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
        await engine.dispose()


@every_hold
async def test_each_locked_deletion_refuses(db, scope, target):
    done, plan = await db.meeting(), await db.meeting("scheduled")
    for mid in (done, plan):
        await db.hold(scope, target or mid)
    with pytest.raises(LegalHoldActive):
        await db.store.delete_planned_meeting(USER, plan)
    with pytest.raises(LegalHoldActive):
        await db.store.prepare_completed_artifact_deletion(USER, done)
    with pytest.raises(LegalHoldActive):
        await db.store.finalize_completed_artifact_deletion(USER, done)
    assert await db.words(done) == 1
    assert (await db.sql("SELECT data ? 'artifact_deletion' FROM meetings WHERE id = :m", m=done))[0][0] is False


@every_hold
async def test_one_recording_refuses(db, scope, target):
    from vexa_meeting_api.outputs.recordings.sql import SqlAlchemyRecordingRepo

    mid = await db.meeting(recordings=[{"id": 5, "user_id": USER}])
    repo = SqlAlchemyRecordingRepo(db._session_factory)
    await db.hold(scope, target or mid)
    with pytest.raises(LegalHoldActive):
        await repo.prepare_recording_deletion(USER, 5)
    with pytest.raises(LegalHoldActive):
        async with repo.deleting(USER, mid):
            raise AssertionError("the object would have been deleted")


@every_hold
async def test_the_trigger_keeps_the_row_from_a_plain_delete(db, scope, target):
    from sqlalchemy.exc import DBAPIError

    mid = await db.meeting()
    await db.sql("DELETE FROM transcriptions")
    hold = await db.hold(scope, target or mid)
    with pytest.raises(DBAPIError, match="under a legal hold"):
        await db.sql("DELETE FROM meetings WHERE id = :m", m=mid)
    await db.lift_hold(hold["id"], lifted_by=1)
    await db.sql("DELETE FROM meetings WHERE id = :m", m=mid)
    assert await db.meeting_exists(mid) is False


async def test_the_account_is_held_by_any_one_of_its_meetings(db):
    await db.meeting(workspace=None)
    held, theirs = await db.meeting(workspace="w2"), await db.meeting(user=8, workspace="w3")
    await db.hold("meeting", theirs)
    await db.assert_not_held(USER)
    for scope, target in (("meeting", held), ("workspace", "w2"), ("account", USER)):
        hold = await db.hold(scope, target)
        with pytest.raises(LegalHoldActive):
            await db.assert_not_held(USER)
        await db.lift_hold(hold["id"], lifted_by=1)


async def test_a_meeting_whose_row_is_gone_is_still_held_through_its_account(db):
    await db.hold("account", USER)
    with pytest.raises(LegalHoldActive):
        await db.assert_not_held(USER, 999)


async def test_a_hold_that_cannot_be_read_refuses_and_says_so_in_the_log(db, capsys):
    mid = await db.meeting()
    await db.sql("DROP TABLE legal_holds CASCADE")
    with pytest.raises(LegalHoldUnreadable):
        await db.store.prepare_completed_artifact_deletion(USER, mid)
    with pytest.raises(LegalHoldUnreadable):
        await db.assert_not_held(USER, mid)
    assert await db.words(mid) == 1
    assert "legal_hold_unreadable" in capsys.readouterr().out


@every_hold
async def test_placing_waits_for_the_deletion_under_way_and_the_next_one_sees_it(db, scope, target):
    mid = await db.meeting()
    entered, leave = asyncio.Event(), asyncio.Event()

    async def one_deletion():
        async with db.deleting(USER, mid):
            entered.set()
            await leave.wait()

    deletion = asyncio.create_task(one_deletion())
    await entered.wait()
    placing = asyncio.create_task(db.hold(scope, target or mid))
    await asyncio.sleep(0.3)
    assert not placing.done()
    leave.set()
    await deletion
    await placing
    with pytest.raises(LegalHoldActive):
        async with db.deleting(USER, mid):
            raise AssertionError("the hold was not seen")


async def test_a_deletion_that_waited_for_the_row_sees_the_hold_placed_meanwhile(db):
    from sqlalchemy import text

    mid = await db.meeting()
    async with db._session_factory() as other:
        await other.execute(text("SELECT 1 FROM meetings WHERE id = :m FOR UPDATE"), {"m": mid})
        deletion = asyncio.create_task(db.store.finalize_completed_artifact_deletion(USER, mid))
        await asyncio.sleep(0.3)
        await db.hold("account", USER)
        await other.commit()
    with pytest.raises(LegalHoldActive):
        await deletion
    assert await db.words(mid) == 1


async def test_a_hold_says_what_it_covers_and_what_was_deleted_before(db):
    await db.meeting()
    gone = await db.meeting()
    await db.store.prepare_completed_artifact_deletion(USER, gone)
    hold = await db.hold("workspace", "w1")
    assert (hold["meetings"], hold["meetings_deleted_before"]) == (2, 1)
    assert await db.lift_hold(hold["id"], lifted_by=2) is True
    assert await db.lift_hold(hold["id"], lifted_by=3) is False
    assert [h["lifted_by"] for h in await db.holds(scope="workspace", target="w1")] == [2]


async def test_what_is_noted_and_the_workspace_do_not_shrink_under_a_hold(db):
    mid = await db.meeting("scheduled", title="Plan", metadata={"crm": "a"}, docs=[{"path": "p"}])
    native = (await db.sql("SELECT platform_specific_id FROM meetings WHERE id = :m", m=mid))[0][0]
    await db.hold("workspace", "w1")
    assert (await db.store.annotate_meeting(USER, mid, metadata={"ticket": "9"}))["id"] == mid
    refused = (
        lambda: db.store.annotate_meeting(USER, mid, title="Other"),
        lambda: db.store.annotate_meeting(USER, mid, metadata={"crm": None}),
        lambda: db.store.disconnect_doc(USER, "google_meet", native, "p"),
        lambda: db.store.bind_workspace(USER, "google_meet", native, "w2"),
        lambda: db.store.update_planned_meeting(USER, mid, {"workspace_id": None}),
        lambda: db.store.update_planned_meeting(USER, mid, {"title": None, "scheduled_at": None}))
    for change in refused:
        with pytest.raises(LegalHoldActive):
            await change()
    data = (await db.sql("SELECT data FROM meetings WHERE id = :m", m=mid))[0][0]
    assert (data["title"], data["workspace_id"], data["metadata"]) == ("Plan", "w1", {"crm": "a", "ticket": "9"})


async def test_a_start_does_not_take_a_held_plan_out_of_its_workspace(db):
    from vexa_meeting_api.bots.spawn.sql.admission_queue import SqlAdmissionQueue
    from vexa_meeting_api.bots.spawn.sql.seats import SqlSeats

    mid = await db.meeting("scheduled", title="Plan")
    native = (await db.sql("SELECT platform_specific_id FROM meetings WHERE id = :m", m=mid))[0][0]
    room = {"user_id": USER, "platform": "google_meet", "native_meeting_id": native}
    hold = await db.hold("workspace", "w1")
    seats, queue = SqlSeats(db._session_factory), SqlAdmissionQueue(db._session_factory)
    for start in (seats.create_meeting_guarded, queue.create_meeting_queued):
        with pytest.raises(LegalHoldActive):
            await start(**room, data={"workspace_id": "w2"})
        assert (await db.sql("SELECT status, data->>'workspace_id' FROM meetings WHERE id = :m", m=mid))[0] == (
            "scheduled", "w1")
    row = await seats.create_meeting_guarded(**room, data={"recording_enabled": True})
    assert (row["id"], row["status"], row["data"]["workspace_id"]) == (mid, "requested", "w1")
    assert await db.store.finalize_completed_artifact_deletion(USER, mid) is False, "a meeting that runs is not deleted"
    await db.sql("UPDATE meetings SET status = 'completed' WHERE id = :m", m=mid)
    with pytest.raises(LegalHoldActive):
        await db.store.finalize_completed_artifact_deletion(USER, mid)

    await db.lift_hold(hold["id"], lifted_by=1)
    free = await db.meeting("scheduled", title="Plan")
    native = (await db.sql("SELECT platform_specific_id FROM meetings WHERE id = :m", m=free))[0][0]
    row = await seats.create_meeting_guarded(**{**room, "native_meeting_id": native}, data={"workspace_id": "w2"})
    assert (row["id"], row["data"]["workspace_id"]) == (free, "w2")


async def test_an_erase_leaves_no_invited_person(db):
    source = {"id": "c", "uid": "u1", "event": {"component": "ann@example.test"}}
    mid = await db.meeting(title="Plan", attendees=[{"email": "ann@example.test"}], metadata={"summary": "Ann agreed"},
                           docs=[{"path": "ann"}], calendar_sources=[source])
    await db.store.prepare_completed_artifact_deletion(USER, mid)
    await db.store.finalize_completed_artifact_deletion(USER, mid)
    data = (await db.sql("SELECT data FROM meetings WHERE id = :m", m=mid))[0][0]
    assert "ann" not in str(data).lower() and "title" not in data and await db.is_erased(mid)


async def test_the_sweeps_queries_and_a_second_pass(db):
    from vexa_meeting_api.meeting.retention.sweep import sweep_expired

    old, held = await db.meeting(), await db.meeting(workspace="w2")
    started = await db.meeting("failed", workspace=None, ended=False)
    young, running = await db.meeting(days_ago=3), await db.meeting("active")
    theirs = await db.meeting(user=8, workspace=None)
    await db.hold("workspace", "w2")

    async def erase(user_id, meeting_id, **_):
        await db.store.prepare_completed_artifact_deletion(user_id, meeting_id, account=True)
        await db.store.finalize_completed_artifact_deletion(user_id, meeting_id, account=True)

    async def sweep(days):
        return await sweep_expired(db, erase, default_days=days, now=NOW)

    assert await sweep(None) == {"erased": 0, "held": 0, "failed": 0}
    await db.set_age("account", str(USER), 40, set_by=1)
    await db.set_age("account", str(USER), 30, set_by=1)
    assert await db.ages() == {("account", str(USER)): 30}
    assert await sweep(None) == {"erased": 2, "held": 1, "failed": 0}
    assert [await db.words(m) for m in (old, started, held, young, running, theirs)] == [0, 0, 1, 1, 1, 1]
    assert await sweep(None) == {"erased": 0, "held": 1, "failed": 0}
    await db.set_age("account", str(USER), None, set_by=1)
    assert await sweep(30) == {"erased": 1, "held": 1, "failed": 0}
    assert await db.words(theirs) == 0


async def test_a_deletion_that_waits_is_listed_once_the_hold_is_lifted(db):
    mid = await db.meeting(delete_when_ended={"requested_at": "x"})
    hold = await db.hold("meeting", mid)
    await db.wait_for_hold(USER, mid)
    assert await db.waiting_for_hold() == []
    await db.lift_hold(hold["id"], lifted_by=1)
    assert await db.waiting_for_hold() == [{"id": mid, "user_id": USER}]


async def test_the_readiness_question_sees_the_hold_functions(db):
    from vexa_shared.meeting_tables.legal_hold import HOLD_TABLES_READABLE

    assert tuple((await db.sql(HOLD_TABLES_READABLE))[0]) == (True, None)
    await db.sql("DROP FUNCTION account_held(integer)")
    ready, reason = (await db.sql(HOLD_TABLES_READABLE))[0]
    assert ready is False and "not made yet" in reason
