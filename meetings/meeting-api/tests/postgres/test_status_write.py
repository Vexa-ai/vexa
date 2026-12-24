"""What a status write and a billing write leave of a meeting row, over the REAL SQL (bots/spawn/sql).
Opt-in: MEETING_API_TEST_DATABASE_URL."""
from __future__ import annotations

import asyncio
import os
from datetime import datetime, timedelta, timezone

import pytest

from vexa_meeting_api.bots.authority import ServiceAuthorityUnreachable, run_service_authority_sweep
from vexa_meeting_api.bots.authority.tests.test_authority import ADMITTED_AT, RecordingAuthority, _decision
from vexa_meeting_api.bots.lifecycle.status import BotStatus, moves_row_forward
from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient
from tests.postgres.test_room_history import _EVENT_TIME

URL = os.getenv("MEETING_API_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="set MEETING_API_TEST_DATABASE_URL to an empty Postgres database")


def with_repo(scenario):
    """Run `scenario(repo, sessions)` over empty tables."""
    async def go():
        from sqlalchemy import text
        from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

        from vexa_meeting_api.bots.spawn.sql.meeting_repo import SqlAlchemyMeetingRepo
        from vexa_meeting_api.meeting.tables.models import Base

        engine = create_async_engine(URL)
        async with engine.begin() as c:
            await c.execute(text(_EVENT_TIME))
            await c.run_sync(Base.metadata.drop_all)
            await c.run_sync(Base.metadata.create_all)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        try:
            await scenario(SqlAlchemyMeetingRepo(sessions), sessions)
        finally:
            async with engine.begin() as c:
                await c.run_sync(Base.metadata.drop_all)
            await engine.dispose()

    asyncio.run(go())


def test_only_a_status_that_moves_the_row_forward_is_written():
    async def scenario(repo, _sessions):
        row = await repo.create_meeting(user_id=1, platform="google_meet", native_meeting_id="m", data={})
        await repo.create_session(meeting_id=row["id"], session_uid="s")

        async def write(status: BotStatus):
            return await repo.update_meeting_status(
                session_uid="s", status=status.value, data={"last": status.value},
                only_over=lambda present: moves_row_forward(present, status))

        assert (await write(BotStatus.ACTIVE))["status"] == "active"
        assert await write(BotStatus.JOINING) is None
        kept = await repo.get_meeting_by_session(session_uid="s")
        assert (kept["status"], kept["data"]["last"]) == ("active", "active")
        assert (await write(BotStatus.COMPLETED))["status"] == "completed"

    with_repo(scenario)


@pytest.mark.parametrize("answer,debt", [
    (_decision(allow=True, action="continue"), 0),
    (ServiceAuthorityUnreachable("down"), 2),
])
def test_a_billing_check_is_no_sign_of_the_bot(answer, debt):
    """A dead bot's row is looked at once it has been quiet for its grace, checks each minute or not."""
    async def scenario(repo, sessions):
        from vexa_meeting_api.meeting.tables.models import Meeting

        quiet_since = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(minutes=10)
        async with sessions() as db:
            row = Meeting(
                user_id=41, platform="google_meet", platform_specific_id="m", status="active",
                bot_container_id="bot-1", updated_at=quiet_since,
                data={"service_authority": {"mode": "enforce", "service_identity": "meeting:1",
                                            "transcription_provider": "vexa"},
                      "status_transition": [{"to": "active", "timestamp": ADMITTED_AT.isoformat(),
                                             "timestamp_source": "producer"}]})
            db.add(row)
            await db.commit()
            meeting = row.id
        await repo.create_session(meeting_id=meeting, session_uid="s")
        async with sessions() as db:
            before = (await db.get(Meeting, meeting)).updated_at

        authority = RecordingAuthority(continuation=answer, continue_when_unavailable=True)
        await run_service_authority_sweep(repo, FakeRuntimeClient(), authority,
                                          now=ADMITTED_AT + timedelta(minutes=2, seconds=1))

        async with sessions() as db:
            row = await db.get(Meeting, meeting)
            assert row.updated_at == before
            kept = row.data["service_authority"]
            assert len(kept.get("debt_boundaries") or []) == debt and (debt or kept["last_boundary_at"])
        stale = await repo.list_stale_nonterminal(stop_grace=60, active_grace=300)
        assert [entry[0] for entry in stale] == [meeting]

        # The answer that stops the service is a change of status, and moves the clock.
        authority.continuation = _decision(allow=False, action="continue", stop_scope="billable_service")
        await run_service_authority_sweep(repo, FakeRuntimeClient(), authority,
                                          now=ADMITTED_AT + timedelta(minutes=5, seconds=1))
        async with sessions() as db:
            row = await db.get(Meeting, meeting)
            assert row.status == "stopping" and row.updated_at > before

    with_repo(scenario)


def test_a_write_the_database_refuses_raises_what_it_raised():
    async def scenario(repo, _sessions):
        row = await repo.create_meeting(user_id=1, platform="google_meet", native_meeting_id="m", data={})
        await repo.create_session(meeting_id=row["id"], session_uid="s")
        with pytest.raises(Exception) as refused:
            await repo.update_meeting_status(session_uid="s", status="active", data={"name": "a\u0000b"})
        assert not isinstance(refused.value, ConnectionError)

    with_repo(scenario)


def test_a_database_that_cannot_be_reached_is_a_connection_error():
    async def go():
        from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

        from vexa_meeting_api.bots.spawn.sql.meeting_repo import SqlAlchemyMeetingRepo

        engine = create_async_engine("postgresql+asyncpg://nobody@127.0.0.1:9/none")
        try:
            with pytest.raises(ConnectionError):
                await SqlAlchemyMeetingRepo(async_sessionmaker(engine)).update_meeting_status(
                    session_uid="s", status="active")
        finally:
            await engine.dispose()

    asyncio.run(go())
