"""#635 · meeting-api DB pool env — the single engine helper reads DB_POOL_SIZE/DB_MAX_OVERFLOW.

A2 (value · meeting-api). Deterministic: assert the kwargs vexa_meeting_api.machinery.infra.db.engine_pool_kwargs hands
to create_async_engine (env → dict), no Postgres needed. build_engine spreads exactly this dict at
every engine site.

Discriminating red→green (on HEAD 563e582 this file is RED): there is no vexa_meeting_api.machinery.infra.db helper and
__main__.py:79 passes only pool_pre_ping=True, so env has no effect.
"""
from __future__ import annotations

import asyncio
import os
import struct

import pytest

from vexa_meeting_api.machinery.infra import db as mdb


def test_engine_pool_kwargs_reads_env(monkeypatch):
    monkeypatch.setenv("DB_POOL_SIZE", "7")
    monkeypatch.setenv("DB_MAX_OVERFLOW", "3")
    kw = mdb.engine_pool_kwargs()
    assert kw == {"pool_size": 7, "max_overflow": 3, "pool_pre_ping": True}


def test_engine_pool_kwargs_defaults(monkeypatch):
    # pre-#635 default ceiling preserved (5 base + 10 overflow = 15) and pool_pre_ping kept.
    monkeypatch.delenv("DB_POOL_SIZE", raising=False)
    monkeypatch.delenv("DB_MAX_OVERFLOW", raising=False)
    kw = mdb.engine_pool_kwargs()
    assert kw == {"pool_size": 5, "max_overflow": 10, "pool_pre_ping": True}


def test_build_engine_applies_pool(monkeypatch):
    # The built async engine's pool reflects the env (create_async_engine builds the pool without
    # connecting). Proves the helper's dict actually reaches the engine, not just its return value.
    # SQLAlchemy is not in the meeting-api offline gate venv (per config.v1 lazy-import discipline);
    # skip the real-engine leg there — the kwargs assertion above is the deterministic discriminator.
    pytest.importorskip("sqlalchemy")
    monkeypatch.setenv("DB_POOL_SIZE", "7")
    monkeypatch.setenv("DB_MAX_OVERFLOW", "3")
    engine = mdb.build_engine("postgresql+asyncpg://u:p@localhost:5432/vexa")
    assert engine.pool.size() == 7
    assert engine.pool._max_overflow == 3


def test_a_failed_write_names_neither_the_words_nor_the_speaker():
    """What a failed statement carried is in SQLAlchemy's error by default, and so in the log."""
    pytest.importorskip("sqlalchemy")
    pytest.importorskip("asyncpg")
    from sqlalchemy.exc import DBAPIError

    from vexa_meeting_api.outputs.transcripts.sql_segments import SEGMENT_UPSERT_SQL

    engine = mdb.build_engine("postgresql+asyncpg://u:p@localhost:5432/vexa")

    def error(hidden):
        return str(DBAPIError(str(SEGMENT_UPSERT_SQL), {"speaker": "Priya Nair", "text": "we ship on Friday"},
                              Exception("connection was closed"), hide_parameters=hidden))

    assert "we ship on Friday" in error(False)
    said = error(engine.sync_engine.hide_parameters)
    assert "connection was closed" in said
    assert "we ship on Friday" not in said and "Priya Nair" not in said


def test_the_startup_packet_carries_no_planner_setting():
    """A pooler (PgBouncer) refuses a connection whose startup packet names a parameter it does not
    know, so the plan mode must not travel there."""
    pytest.importorskip("asyncpg")
    startup: dict = {}

    async def pooler(reader, writer):
        while True:
            size = struct.unpack("!I", await reader.readexactly(4))[0]
            body = await reader.readexactly(size - 4)
            code = struct.unpack("!I", body[:4])[0]
            if code == 80877103:                    # SSLRequest: refuse, the client goes on in clear
                writer.write(b"N")
                continue
            words = body[4:].rstrip(b"\0").split(b"\0")
            startup.update(zip(words[::2], words[1::2]))
            writer.close()
            return

    async def connect():
        server = await asyncio.start_server(pooler, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        engine = mdb.build_engine(f"postgresql+asyncpg://u:p@127.0.0.1:{port}/vexa")
        with pytest.raises(Exception):
            async with engine.connect():
                pass
        await engine.dispose()
        server.close()

    asyncio.run(connect())
    assert startup[b"user"] == b"u"
    assert b"plan_cache_mode" not in startup


def test_every_new_connection_forces_custom_plans():
    pytest.importorskip("sqlalchemy")
    sent = []

    class _Driver:
        async def execute(self, sql):
            sent.append(sql)

    class _Connection:
        def run_async(self, fn):
            asyncio.run(fn(_Driver()))

    engine = mdb.build_engine("postgresql+asyncpg://u:p@localhost:5432/vexa")
    # the dialect's own listener (its JSON codecs) wants a real connection; run the module's
    for listener in engine.sync_engine.pool.dispatch.connect:
        if getattr(listener, "__module__", "") == mdb.__name__:
            listener(_Connection(), None)
    assert sent == ["SET plan_cache_mode = force_custom_plan"]


@pytest.mark.skipif(not os.getenv("MEETING_API_TEST_DATABASE_URL"),
                    reason="set MEETING_API_TEST_DATABASE_URL to a Postgres database")
def test_custom_plans_hold_across_rollback_and_reuse():
    async def go():
        from sqlalchemy import text

        engine = mdb.build_engine(os.environ["MEETING_API_TEST_DATABASE_URL"])
        for _ in range(2):                          # the second checkout reuses the connection
            async with engine.connect() as conn:
                assert (await conn.execute(text("SHOW plan_cache_mode"))).scalar() == "force_custom_plan"
                await conn.rollback()
                assert (await conn.execute(text("SHOW plan_cache_mode"))).scalar() == "force_custom_plan"
        await engine.dispose()

    asyncio.run(go())
