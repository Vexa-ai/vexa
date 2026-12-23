"""The two reads behind hot bots over the REAL SQL (bot_spawn/adapters.py): the launches the automatic stop
judges, and the newest rollout a bot was launched on. Opt-in: MEETING_API_TEST_DATABASE_URL."""
from __future__ import annotations

import asyncio
import os
from datetime import datetime, timedelta, timezone

import pytest

from tests.postgres.test_room_history import _EVENT_TIME
from doubles.places import REPO

URL = os.getenv("MEETING_API_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="set MEETING_API_TEST_DATABASE_URL to an empty Postgres database")


def test_the_automatic_stop_reads_the_launches_of_one_variant():
    async def go():
        from sqlalchemy import select, text
        from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

        from vexa_meeting_api.bots.spawn.sql.meeting_repo import SqlAlchemyMeetingRepo
        from vexa_meeting_api.meeting.tables.models import Base, Meeting, MeetingSession

        engine = create_async_engine(URL)
        async with engine.begin() as c:
            await c.execute(text(_EVENT_TIME))
            await c.run_sync(Base.metadata.drop_all)
            await c.run_sync(Base.metadata.create_all)
        sf = async_sessionmaker(engine, expire_on_commit=False)
        repo = SqlAlchemyMeetingRepo(sf)
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        assert await repo.latest_bot_hot_rollout() is None and await repo.bot_hot_launches("f1", limit=9) == []

        def row(room, age_h, fingerprint, rev, ran=True, sha=None, content=None, **data):
            at = now - timedelta(hours=age_h)
            hot = {"bot_hot": {"fingerprint": fingerprint, "rollout_rev": rev, "reason": "everyone",
                               **({"content": content} if content else {}),
                               "launched": int(at.replace(tzinfo=timezone.utc).timestamp())},
                   "bot_hot_used": {"rev": rev, "sha256": sha}} if fingerprint else {}
            return Meeting(user_id=1, platform="google_meet", platform_specific_id=room, status="failed",
                           created_at=now - timedelta(days=90),                      # the launch counts, not the meeting's age
                           sessions=[MeetingSession(session_uid=room, session_start_time=at.replace(tzinfo=timezone.utc))],
                           data={**hot, **({"bot_hot_ran": {"join": {"source": "bundle"}}} if ran else {}), **data})

        async with sf() as db:
            db.add_all([row("aaa", 3, "f1", 9), row("bbb", 1, "f1", 10, stop_requested=True, completion_reason="stopped", status_transition=[{"to": "failed"}]),
                        row("old", 24 * 31, "f1", 9),
                        row("ccc", 2, "f1", 10, ran=False), row("ddd", 2, "f2", 4), row("eee", 1, None, 0, ran=False)])
            await db.commit()
        rows = await repo.bot_hot_launches("f1", limit=9)
        assert [r["native_meeting_id"] for r in rows] == ["bbb", "ccc", "aaa"]       # newest first, of the last 30 days
        assert rows[0]["stop_requested"] is True and rows[0]["active"] is False and rows[1]["ran"] is None
        assert rows[0]["user_id"] == 1 and rows[0]["reason"] == "stopped"
        assert rows[0]["chosen"]["reason"] == "everyone" and rows[0]["ran"] == {"join": {"source": "bundle"}}
        assert [r["native_meeting_id"] for r in await repo.bot_hot_launches("f1", limit=1)] == ["bbb"]
        # the window is given as another read's own launched_at values
        assert [r["native_meeting_id"] for r in
                await repo.bot_hot_launches("f1", limit=9, since=rows[2]["launched_at"], until=rows[2]["launched_at"])] == ["aaa"]
        assert await repo.latest_bot_hot_rollout() == (10, None)                                 # a number: 10 is after 9
        async def launched(*rows):
            async with sf() as db:
                db.add_all(rows)
                await db.commit()
        # by content: the same code and values launched under another name, also in a run kept from before
        await launched(row("cn1", 2, "f5", 10, content="c1"),
                       row("cn2", 1, "f6", 10, content="c2", bot_hot_before=[{"bot_hot": {
                           "fingerprint": "f7", "content": "c1", "reason": "everyone",
                           "launched": int((now - timedelta(hours=1, minutes=30)).replace(tzinfo=timezone.utc).timestamp())}, "status": "failed"}]))
        assert [r["native_meeting_id"] for r in await repo.bot_hot_launches("f8", content="c1", limit=9)] == ["cn2", "cn1"]
        assert [r["native_meeting_id"] for r in await repo.bot_hot_launches("f8", limit=9)] == []
        assert [r["native_meeting_id"] for r in await repo.bot_hot_launches("f1", content="c9", limit=9)] == ["bbb", "ccc", "aaa"]
        async with sf() as db:                                                       # the newest launch reopened an old meeting
            old = (await db.execute(select(Meeting).where(Meeting.platform_specific_id == "aaa"))).scalar_one()
            old.data = {**old.data, "bot_hot_used": {"rev": 11, "sha256": None}}
            await db.commit()
        assert await repo.latest_bot_hot_rollout() == (11, None)
        # the same revision, recorded with its hash by one launch and without by the newest
        await launched(row("ggg", 0, "f4", 11, sha="ab"), row("hhh", 0, "f4", 11))
        assert await repo.latest_bot_hot_rollout() == (11, "ab")
        # a revision as large as the loader takes, long ago, and the launches since by a process still on an older one
        await launched(row("iii", 9000, "f4", 2**53 - 1, sha="cd"), *[row(f"y{n}", 0, "f4", 11, sha="ab") for n in range(400)])
        assert await repo.latest_bot_hot_rollout() == (2**53 - 1, "cd")
        async with sf() as db:                                                       # through the index on data
            await db.execute(text("set local enable_seqscan = off"))
            plan = " ".join((await db.execute(text("explain select 1 from meetings where data ? 'bot_hot_used'"))).scalars())
            assert "ix_meeting_data_gin" in plan
        async with engine.begin() as c:
            await c.run_sync(Base.metadata.drop_all)
        await engine.dispose()
    asyncio.run(go())


@pytest.mark.parametrize("path", ["reopen", "respawn", "claim"])
def test_two_processes_that_launch_one_room_at_once_keep_the_newer_rollout(path):
    """One is still on revision 8 and waits for the row while the other writes its 10."""
    async def go():
        from sqlalchemy import select, text
        from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

        from vexa_meeting_api.bots.spawn.sql.meeting_repo import SqlAlchemyMeetingRepo
        from vexa_meeting_api.meeting.tables.models import Base, Meeting

        engine = create_async_engine(URL)
        async with engine.begin() as c:
            await c.execute(text(_EVENT_TIME))
            await c.run_sync(Base.metadata.drop_all)
            await c.run_sync(Base.metadata.create_all)
        sf = async_sessionmaker(engine, expire_on_commit=False)
        repo = SqlAlchemyMeetingRepo(sf)
        used = lambda rev: {"bot_hot_used": {"rev": rev, "sha256": str(rev)}}
        async with sf() as db:
            db.add(Meeting(user_id=1, platform="google_meet", platform_specific_id="room",
                           status="idle" if path == "claim" else "completed", data=used(7)))
            await db.commit()
            meeting_id = (await db.execute(select(Meeting.id))).scalar_one()

        async def launch(rev):
            if path == "reopen":
                await repo.reopen_meeting(meeting_id=meeting_id, user_id=1, data_patch=used(rev))
            elif path == "respawn":
                await repo.merge_meeting_data(meeting_id, used(rev))
            else:
                await repo.create_meeting_guarded(user_id=1, platform="google_meet", native_meeting_id="room", data=used(rev))

        async with sf() as db:
            row = (await db.execute(select(Meeting).where(Meeting.id == meeting_id).with_for_update())).scalar_one()
            late = asyncio.create_task(launch(8))
            for _ in range(200):                                                     # until it waits for this row's lock
                await asyncio.sleep(0.02)
                async with sf() as other:
                    if (await other.execute(text("select count(*) from pg_locks where not granted"))).scalar_one():
                        break
            else:
                raise AssertionError("the late launch never waited")
            row.data = {**row.data, **used(10)}
            await db.commit()
        await late
        async with sf() as db:
            row = (await db.execute(select(Meeting))).scalar_one()
            assert row.status == ("completed" if path == "respawn" else "requested") and row.data == {**row.data, **used(10)}
        assert await repo.latest_bot_hot_rollout() == (10, "10")
        await engine.dispose()
    asyncio.run(go())


def test_a_claimed_plan_starts_without_the_report_of_the_run_before():
    """PUT …/intent made the ended meeting a plan again; the launch that claims it must not inherit joined: true."""
    async def go():
        from sqlalchemy import select, text
        from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

        from vexa_meeting_api.bots.spawn.sql.meeting_repo import SqlAlchemyMeetingRepo
        from vexa_meeting_api.meeting.tables.models import Base, Meeting, MeetingSession

        engine = create_async_engine(URL)
        async with engine.begin() as c:
            await c.execute(text(_EVENT_TIME))
            await c.run_sync(Base.metadata.drop_all)
            await c.run_sync(Base.metadata.create_all)
        sf = async_sessionmaker(engine, expire_on_commit=False)
        repo = SqlAlchemyMeetingRepo(sf)
        start = int(datetime.now(timezone.utc).timestamp())
        joined = {"bot_hot": {"fingerprint": "f0", "reason": "everyone", "launched": start - 60},
                  "bot_hot_ran": {"join": {"source": "bundle"}, "joined": True}, "completion_reason": "left",
                  "status_transition": [{"to": "active"}, {"to": "completed"}]}
        async with sf() as db:
            db.add(Meeting(user_id=1, platform="google_meet", platform_specific_id="room", status="idle", data=joined))
            await db.commit()
        row = await repo.create_meeting_guarded(user_id=1, platform="google_meet", native_meeting_id="room",
                                                data={"bot_hot": {"fingerprint": "f1", "reason": "everyone", "launched": start}})
        async with sf() as db:
            db.add(MeetingSession(meeting_id=row["id"], session_uid="s1",
                                  session_start_time=datetime.now(timezone.utc)))
            await db.commit()
        await repo.merge_meeting_data(row["id"], {"bot_hot_ran": {"join": {"source": "bundle"}},
                                                  "status_transition": [{"to": "joining"}, {"to": "failed"}]})
        async with sf() as db:
            data = (await db.execute(select(Meeting.data))).scalar_one()
        assert data["bot_hot_ran"] == {"join": {"source": "bundle"}} and "completion_reason" not in data
        assert data["bot_hot_before"][0]["bot_hot_ran"]["joined"] is True and data["bot_hot_before"][0]["status"] == "completed"
        launches = await repo.bot_hot_launches("f1", limit=9)
        assert [(r["ran"] or {}).get("joined") for r in launches] == [None]
        assert await repo.bot_hot_launches("f0", limit=9) != []
        await engine.dispose()
    asyncio.run(go())


def test_only_a_meeting_s_newest_session_is_newest():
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
        repo = SqlAlchemyMeetingRepo(async_sessionmaker(engine, expire_on_commit=False))
        one = await repo.create_meeting(user_id=1, platform="google_meet", native_meeting_id="a", data={})
        two = await repo.create_meeting(user_id=1, platform="google_meet", native_meeting_id="b", data={})
        for meeting, uid in ((one, "a1"), (two, "b1"), (one, "a2")):
            await repo.create_session(meeting_id=meeting["id"], session_uid=uid)
        got = [await repo.is_newest_session(session_uid=u) for u in ("a1", "a2", "b1", "none")]
        assert got == [False, True, True, None]
        await engine.dispose()
    asyncio.run(go())


def test_a_continued_meeting_counts_each_of_its_launches():
    async def go():
        from sqlalchemy import select, text, update
        from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

        from vexa_meeting_api.bots.hot import autostop
        from vexa_meeting_api.bots.spawn.sql.meeting_repo import SqlAlchemyMeetingRepo
        from vexa_meeting_api.meeting.tables.models import Base, Meeting

        engine = create_async_engine(URL)
        async with engine.begin() as c:
            await c.execute(text(_EVENT_TIME))
            await c.run_sync(Base.metadata.drop_all)
            await c.run_sync(Base.metadata.create_all)
        sf = async_sessionmaker(engine, expire_on_commit=False)
        repo = SqlAlchemyMeetingRepo(sf)
        start = int(datetime.now(timezone.utc).timestamp()) - 1000
        hot = lambda n, f="f1": {"bot_hot": {"fingerprint": f, "reason": "test_room", "launched": start + n, "join": {"version": "j2"}}, "bot_hot_ran": None}
        # 4,000 characters Postgres takes, in the one text of a launch's record that a person writes
        row = await repo.create_meeting_guarded(user_id=1, platform="google_meet", native_meeting_id="room",
                                                data={**hot(0), "odd": "\x01\u2028\U0001f600" * 1000})
        for n in range(4):
            if n:
                await repo.reopen_meeting(meeting_id=row["id"], user_id=1, data_patch=hot(n))
            await repo.create_session(meeting_id=row["id"], session_uid=f"s{n}")
            await repo.merge_meeting_data(row["id"], {"bot_hot_ran": {"join": {"source": "bundle"}, **({} if n else {"joined": True})},
                                                      "status_transition": [{"to": "active"}]})
            async with sf() as db:
                await db.execute(update(Meeting).values(status="failed" if n else "completed"))
                await db.commit()
        rows = await repo.bot_hot_launches("f1", limit=9)
        assert [autostop.outcome(r) for r in rows] == [False, False, False, True] and "test room" in autostop.verdict(rows, [])
        await repo.reopen_meeting(meeting_id=row["id"], user_id=1, data_patch=hot(5, "f2"))                 # on other content since
        assert [autostop.outcome(r) for r in await repo.bot_hot_launches("f1", limit=2)] == [False, False]
        assert len(await repo.bot_hot_launches("f1", limit=9, until=rows[2]["launched_at"])) == 2
        async with sf() as db:                                                                   # the README's comparison
            found = (await db.execute(text(_readme_query()))).all()
        assert {(r.ran, r.launches, float(r.joined)) for r in found} == {("bundle", 4, 0.25)}, found
        async with engine.begin() as c:
            await c.run_sync(Base.metadata.drop_all)
        await engine.dispose()
    asyncio.run(go())


def _readme_query():
    from pathlib import Path
    text = (REPO / "meetings/shared/contracts/bot-hot.v1/README.md").read_text()
    return text.split("## Comparing variants")[1].split("```sql\n")[1].split("```")[0].replace(":", "\\:")
