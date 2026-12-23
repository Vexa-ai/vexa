"""The seat count through the routes, on real Postgres.

Opt-in: set MEETING_API_TEST_DATABASE_URL to an EMPTY Postgres database (the schema is created and
dropped here), e.g. a throwaway `postgres:16` container."""
from __future__ import annotations

import asyncio
import os
from datetime import datetime, timezone

import httpx
import pytest

from tests.postgres.test_bundle_export_import import _EVENT_TIME

URL = os.getenv("MEETING_API_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="set MEETING_API_TEST_DATABASE_URL to an empty Postgres database")
USER = 7
H = {"x-user-id": str(USER), "x-user-limits": "1"}
SEATS = ("requested", "joining", "awaiting_admission", "needs_help", "active")
AT = "2027-01-01T10:00:00Z"


@pytest.fixture(autouse=True)
def _token_secret(monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", "t" * 32)


class _Authority:
    """The balance check's admission half: it allows, and stamps the run as one it watches."""
    configured, mode = True, "enforce"

    async def decide(self, request):
        from vexa_meeting_api.bots.authority.adapters import AllowAllServiceAuthority

        return await AllowAllServiceAuthority().decide(request)


class _Ctx:
    def __init__(self, sf, repo, store, runtime, client):
        self.sf, self.repo, self.store, self.runtime, self.client = sf, repo, store, runtime, client

    async def post(self, native, **body):
        return await self.client.post("/bots", headers=H, json={
            "platform": "google_meet", "native_meeting_id": native, "bot_name": "b", **body})

    async def row(self, native, **cols):
        from vexa_meeting_api.meeting.tables.models import Meeting

        async with self.sf() as db:
            m = Meeting(user_id=USER, platform="google_meet", platform_specific_id=native,
                        **{"data": {}, **cols})
            db.add(m)
            await db.commit()
            return m.id

    async def status(self, mid, new=None):
        from vexa_meeting_api.meeting.tables.models import Meeting

        async with self.sf() as db:
            m = await db.get(Meeting, mid)
            if new and m is not None:
                m.status = new
                await db.commit()
            return m.status if m is not None else None

    async def sql(self, statement, **kw):
        from sqlalchemy import text

        async with self.sf() as db:
            await db.execute(text(statement), kw)
            await db.commit()

    async def watched(self):
        return [r["id"] for r in await self.repo.list_service_authority_sessions()]


def _run(body, more=None):
    """``body`` with an app of its own; ``more(session_factory)`` gives further parts of that app."""
    async def main():
        from sqlalchemy import text
        from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

        from vexa_meeting_api.app import create_app
        from vexa_meeting_api.bots.spawn.sql.meeting_repo import SqlAlchemyMeetingRepo
        from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient
        from vexa_meeting_api.outputs.transcripts.adapters import SqlAlchemyTranscriptStore
        from vexa_meeting_api.bots.lifecycle.stop.router import InMemoryCommandPublisher
        from vexa_meeting_api.meeting.tables.models import Base

        engine = create_async_engine(URL, pool_size=20)
        async with engine.begin() as conn:
            await conn.execute(text(_EVENT_TIME))
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)
        sf = async_sessionmaker(engine, expire_on_commit=False)
        repo, store, runtime = SqlAlchemyMeetingRepo(sf), SqlAlchemyTranscriptStore(sf), FakeRuntimeClient()
        app = create_app(transcript_store=store, meeting_repo=repo, runtime=runtime,
                         service_authority=_Authority(), token_secret="t" * 32,
                         command_publisher=InMemoryCommandPublisher(), **(more(sf) if more else {}))
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://m") as client:
                await body(_Ctx(sf, repo, store, runtime, client))
        finally:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.drop_all)
            await engine.dispose()

    asyncio.run(main())


def _intent(native):
    return f"/meetings/google_meet/{native}/intent"


@pytest.mark.parametrize("live", ["requested", "joining", "awaiting_admission", "needs_help", "active"])
def test_an_intent_on_a_running_meeting_is_refused(live):
    async def body(c):
        first = (await c.post("aaa-aaaa-aaa")).json()["id"]
        await c.status(first, live)
        for intent in ({"intent": "idle"}, {"intent": "scheduled", "at": AT}):
            r = await c.client.put(_intent("aaa-aaaa-aaa"), headers=H, json=intent)
            assert r.status_code == 409, r.text
        assert await c.status(first) == live
        assert (await c.post("bbb-bbbb-bbb")).status_code == 429
        assert len(c.runtime.specs) == 1

    _run(body)


def test_a_running_meeting_keeps_its_status_on_every_owner_route():
    async def body(c):
        mid = (await c.post("aaa-aaaa-aaa")).json()["id"]
        await c.status(mid, "active")
        assert await c.watched() == [mid]
        room = "/meetings/google_meet/aaa-aaaa-aaa"
        tries = [
            ("PUT", _intent("aaa-aaaa-aaa"), {"intent": "idle"}),
            ("PUT", _intent("aaa-aaaa-aaa"), {"intent": "scheduled", "at": AT}),
            ("PATCH", f"/meetings/{mid}", {"scheduled_at": None}),
            ("PATCH", f"/meetings/{mid}", {"scheduled_at": AT}),
            ("PATCH", room, {"scheduled_at": None}),
            ("DELETE", f"/meetings/{mid}", None),
            ("DELETE", room, None),
        ]
        for method, path, payload in tries:
            r = await c.client.request(method, path, headers=H, json=payload)
            assert r.status_code == 409, (method, path, r.text)
            assert await c.watched() == [mid], (method, path)
        assert await c.repo.count_active_bots(user_id=USER) == 1

    _run(body)


def test_a_plan_is_still_planned_and_unplanned():
    async def body(c):
        mid = await c.row("aaa-aaaa-aaa", status="idle")
        for intent, want in (({"intent": "scheduled", "at": AT}, "scheduled"), ({"intent": "idle"}, "idle")):
            r = await c.client.put(_intent("aaa-aaaa-aaa"), headers=H, json=intent)
            assert r.status_code == 200 and await c.status(mid) == want

    _run(body)


def test_continued_runs_are_counted_one_at_a_time():
    async def body(c):
        for round_ in range(3):
            rooms = [f"aaa-aaa{n}-aa{round_}" for n in "abcdef"]
            mids = [await c.row(r, status="completed") for r in rooms]
            answers = await asyncio.gather(*(c.post(r, continue_meeting=True) for r in rooms))
            assert sorted(a.status_code for a in answers) == [201, 429, 429, 429, 429, 429]
            live = [m for m in mids if await c.status(m) in SEATS]
            assert len(live) == 1
            await c.status(live[0], "completed")

    _run(body)


def test_continued_and_new_runs_share_one_count():
    async def body(c):
        await c.row("aaa-aaaa-aaa", status="completed")
        answers = await asyncio.gather(c.post("aaa-aaaa-aaa", continue_meeting=True), c.post("bbb-bbbb-bbb"),
                                       c.post("ccc-cccc-ccc"))
        assert sorted(a.status_code for a in answers) == [201, 429, 429]

    _run(body)


def test_a_stop_of_a_plan_that_has_started_is_a_stop_of_its_bot():
    async def body(c):
        mid = await c.row("aaa-aaaa-aaa", status="scheduled", data={"scheduled_at": AT})
        read = c.repo.find_active_rows

        async def then_started(*a):
            rows = await read(*a)
            await c.status(mid, "active")
            return rows
        c.repo.find_active_rows = then_started
        r = await c.client.delete("/bots/google_meet/aaa-aaaa-aaa", headers=H)
        assert r.status_code == 200 and r.json()["cancelled"] == []
        assert await c.status(mid) != "failed"
        assert (await c.repo.get_meeting(mid))["data"]["stop_requested"] is True

    _run(body)


def test_old_requested_rows_without_a_session_are_not_counted():
    async def body(c):
        old = "now()::timestamp - interval '2 hours'"
        for n in range(101):
            await c.row(f"old-{n:04d}-row", status="requested",
                        **({"bot_container_id": f"w-{n}"} if n % 10 == 0 else {}))
        await c.sql(f"UPDATE meetings SET updated_at = {old}")
        three = {**H, "x-user-limits": "3"}

        async def start(n, **more):
            return (await c.client.post("/bots", headers=three, json={
                "platform": "google_meet", "native_meeting_id": f"new-{n:04d}-row", **more})).status_code
        await c.row("new-0002-row", status="completed")
        assert await c.repo.count_active_bots(user_id=USER) == 0
        shown = (await c.client.get("/bots/status", headers=H)).json()
        assert shown["count"] == 0
        assert [await start(0), await start(1), await start(2, continue_meeting=True), await start(3)] == [
            201, 201, 201, 429]
        assert (await c.client.get("/bots/status", headers=H)).json()["count"] == 3
        assert len(await c.repo.list_live_meetings()) == 3

    _run(body)


@pytest.mark.parametrize("row", ["fresh", "old with a session", "never changed"])
def test_every_other_requested_row_is_counted(row):
    async def body(c):
        mid = await c.row("aaa-aaaa-aaa", status="requested")
        if row == "old with a session":
            await c.repo.create_session(meeting_id=mid, session_uid="s-1")
        if row != "fresh":
            await c.sql("UPDATE meetings SET updated_at = " + (
                "now()::timestamp - interval '2 hours'" if row.startswith("old") else "NULL"))
        assert (await c.post("bbb-bbbb-bbb")).status_code == 429

    _run(body)


def test_the_calendar_starts_by_the_same_count():
    from vexa_meeting_api.bots.spawn.auto_join.sweep import auto_join_tick

    async def body(c):
        now = datetime.now(timezone.utc)
        await c.row("old-aaaa-aaa", status="requested")
        await c.sql("UPDATE meetings SET updated_at = now()::timestamp - interval '2 hours'")
        for room in ("aaa-aaaa-aaa", "bbb-bbbb-bbb"):
            await c.row(room, status="scheduled", data={
                "scheduled_at": now.isoformat(), "auto_join": True,
                "constructed_meeting_url": f"https://meet.google.com/{room}"})

        async def context(user_id):
            return {"max_concurrent": 1}
        counters = await auto_join_tick(c.repo, c.runtime, fetch_bot_context=context, token_secret="t" * 32,
                                        now=now)
        assert counters["spawned"] == 1 and len(c.runtime.specs) == 1, counters

    _run(body)


@pytest.mark.parametrize("continued", [False, True])
def test_a_start_that_waits_too_long_for_the_account_answers_503(monkeypatch, continued):
    from sqlalchemy import text

    from vexa_meeting_api.bots.spawn.sql import seats

    monkeypatch.setattr(seats, "ACCOUNT_LOCK_WAIT", "200ms")

    async def body(c):
        await c.row("aaa-aaaa-aaa", status="completed")
        async with c.sf() as other:
            await other.execute(text(f"SELECT pg_advisory_xact_lock({USER})"))
            r = await asyncio.wait_for(c.post("aaa-aaaa-aaa", continue_meeting=continued), 20)
            assert r.status_code == 503 and int(r.headers["retry-after"]) > 0, r.text
        assert (await c.post("aaa-aaaa-aaa", continue_meeting=continued)).status_code == 201

    _run(body)


def test_a_continued_run_beside_an_open_row_of_the_same_room_is_a_conflict():
    async def body(c):
        ended = await c.row("aaa-aaaa-aaa", status="completed")
        find = c.repo.find_latest

        async def then_planned(*a):
            row = await find(*a)
            await c.row("aaa-aaaa-aaa", status="scheduled", data={"scheduled_at": AT})
            return row
        c.repo.find_latest = then_planned
        r = await c.post("aaa-aaaa-aaa", continue_meeting=True)
        assert r.status_code == 409, r.text
        assert await c.status(ended) == "completed" and not c.runtime.specs

    _run(body)


def test_the_409_of_an_intent_names_the_meeting():
    async def body(c):
        mid = (await c.post("aaa-aaaa-aaa")).json()["id"]
        for status, says in (("active", "DELETE /bots/google_meet/aaa-aaaa-aaa"), ("stopping", "is leaving")):
            await c.status(mid, status)
            r = await c.client.put(_intent("aaa-aaaa-aaa"), headers=H, json={"intent": "idle"})
            assert r.status_code == 409 and says in r.json()["detail"] and "{" not in r.json()["detail"]

    _run(body)


@pytest.mark.parametrize("data,refusal", [
    ({"stop_requested": True}, "MeetingStopped"),
    ({"artifact_deletion": {"state": "pending"}}, "DuplicateMeeting"),
    ({"artifact_deletion": {"state": "completed"}}, "DuplicateMeeting"),
    ({"recordings": [{"id": 1, "deletion_pending": True}]}, "DuplicateMeeting")],
    ids=["stopped", "being deleted", "deleted", "a recording being deleted"])
def test_a_stopped_or_deleted_meeting_is_not_continued_in_its_row(data, refusal):
    """The store refuses by itself, and through the route no run starts in that row."""
    async def body(c):
        from vexa_meeting_api.bots.spawn import ports

        mid = await c.row("aaa-aaaa-aaa", status="completed", data=data)
        before = await c.repo.get_meeting(mid)
        with pytest.raises(getattr(ports, refusal)):
            await c.repo.reopen_meeting(meeting_id=mid, user_id=USER, session_uid="s-1")
        assert await c.repo.get_meeting(mid) == before and not await c.repo.list_sessions(meeting_id=mid)
        r = await c.post("aaa-aaaa-aaa", continue_meeting=True)
        assert r.status_code == 409 if refusal == "MeetingStopped" else r.json()["id"] != mid, r.text
        assert await c.repo.get_meeting(mid) == before

    _run(body)
