"""Debt minutes of an authority outage over the REAL SQL (bots/spawn/sql): booked once, kept
when the meeting ends, settled once. Opt-in: MEETING_API_TEST_DATABASE_URL."""
from __future__ import annotations

import asyncio
import os
from datetime import timedelta

import pytest

from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient
from vexa_meeting_api.bots.authority import ServiceAuthorityUnreachable, run_service_authority_sweep
from tests.postgres.test_room_history import _EVENT_TIME
from vexa_meeting_api.bots.authority.tests.test_authority import ADMITTED_AT, RecordingAuthority, _decision

URL = os.getenv("MEETING_API_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="set MEETING_API_TEST_DATABASE_URL to an empty Postgres database")


@pytest.mark.parametrize("ended,answer,status,deleted", [
    (True, _decision(allow=True, action="continue"), "completed", 0),
    (True, _decision(allow=False, action="continue", stop_scope="billable_service"), "completed", 0),
    (False, _decision(allow=False, action="continue", stop_scope="billable_service",
                       reason="insufficient_balance"), "stopping", 1),
])
def test_debt_minutes_survive_the_meeting_and_are_settled_once(ended, answer, status, deleted):
    async def go():
        from sqlalchemy import text
        from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

        from vexa_meeting_api.bots.spawn.sql.meeting_repo import SqlAlchemyMeetingRepo
        from vexa_meeting_api.meeting.tables.models import Base, Meeting

        engine = create_async_engine(URL)
        async with engine.begin() as c:
            await c.execute(text(_EVENT_TIME))
            await c.run_sync(Base.metadata.drop_all)
            await c.run_sync(Base.metadata.create_all)
        sf = async_sessionmaker(engine, expire_on_commit=False)
        async with sf() as db:
            row = Meeting(
                user_id=41, platform="google_meet", platform_specific_id="aaa-bbbb-ccc", status="active",
                bot_container_id="bot-1",
                data={"service_authority": {"mode": "enforce", "service_identity": "meeting:1",
                                            "transcription_provider": "vexa"},
                      "status_transition": [{"to": "active", "timestamp": ADMITTED_AT.isoformat(),
                                             "timestamp_source": "producer"}]})
            db.add(row)
            await db.commit()
            mid = row.id

        async def stored():
            async with sf() as db:
                m = await db.get(Meeting, mid)
                return m.status, m.data

        repo, runtime = SqlAlchemyMeetingRepo(sf), FakeRuntimeClient()
        authority = RecordingAuthority(continuation=ServiceAuthorityUnreachable("down"),
                                       continue_when_unavailable=True)

        async def sweep(minute):
            return await run_service_authority_sweep(
                repo, runtime, authority, now=ADMITTED_AT + timedelta(minutes=minute, seconds=1))

        try:
            await sweep(2)
            await sweep(2)
            now, data = await stored()
            assert now == "active" and len(data["service_authority"]["debt_boundaries"]) == 2
            if ended:
                async with sf() as db:
                    (await db.get(Meeting, mid)).status = "completed"
                    await db.commit()

            authority.continuation = answer
            await sweep(2)
            await sweep(2)                      # a stopped row's later minutes come one sweep on
            asked = len(authority.requests)
            assert (await sweep(2)).decisions == 0 and len(authority.requests) == asked

            now, data = await stored()
            kept = data["service_authority"]
            assert now == status and len(runtime.deleted) == deleted
            assert (kept["debt_open"], kept["debt_boundaries"], kept["debt_settled_count"]) == (False, [], 2)
            assert bool(data.get("stop_requested")) is (not ended)
            assert data.get("stopped_by_authority") == (None if ended else "insufficient_balance")
        finally:
            async with engine.begin() as c:
                await c.run_sync(Base.metadata.drop_all)
            await engine.dispose()

    asyncio.run(go())
