"""The migration step tries again what an open transaction kept it from doing, on a real Postgres (docker).

Two cases, each let go within the time and not let go: an older transaction is open, so the index cannot be
made; one row is held, so it gets no hash. Whoever reads or writes other keys meanwhile does not wait.
"""
import asyncio
import threading
import time

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.ext.asyncio import create_async_engine

from vexa_identity.schema import key_hashes, sync as sync_mod
from vexa_identity.schema.key_hashes import KeyHashes
from vexa_identity.schema.models import Base
from vexa_identity.schema.sync import ensure_schema, ensure_schema_sync
from conftest import requires_docker

pytestmark = requires_docker
DONE = KeyHashes(0, "valid and unique")


@pytest.fixture()
def db(pg_url, monkeypatch):
    """A database of the previous release with three keys, and short waits."""
    monkeypatch.setattr(sync_mod, "CONCURRENT_LOCK_TIMEOUT_MS", 300)
    monkeypatch.setattr(key_hashes, "TRY_FOR_S", 3)
    monkeypatch.setattr(key_hashes, "PAUSE_S", 0.5)
    engine = create_engine(pg_url)
    Base.metadata.drop_all(engine)
    ensure_schema_sync(engine, Base)
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE api_tokens DROP COLUMN token_hash"))
        conn.execute(text("CREATE TABLE IF NOT EXISTS elsewhere (n int)"))
        uid = conn.execute(text("INSERT INTO users (email) VALUES ('ada@example.test') RETURNING id")).scalar()
        conn.execute(text("INSERT INTO api_tokens (token, user_id) SELECT 'vxa_bot_' || g, :u "
                          "FROM generate_series(1, 3) g"), {"u": uid})
    yield engine
    engine.dispose()


class _Holder:
    """A transaction of somebody else, kept open until `let_go`."""

    def __init__(self, db, *statements):
        self.conn = db.connect().execution_options(isolation_level="REPEATABLE READ")
        self.tx = self.conn.begin()
        for statement in statements:
            self.conn.execute(text(statement))

    def let_go(self):
        self.tx.rollback()
        self.conn.close()


# Older than the index and nowhere near the table: the index waits for its snapshot.
OLDER = ("SELECT count(*) FROM elsewhere",)
ONE_ROW = ("SELECT 1 FROM api_tokens WHERE token = 'vxa_bot_2' FOR UPDATE",)


def _migrate(url, let_go=None, after=0.0):
    async def run():
        engine = create_async_engine(url, pool_size=1, max_overflow=0)
        try:
            await ensure_schema(engine, Base)
            first = await key_hashes._run(engine, key_hashes._read)
            if let_go:
                threading.Timer(after, let_go).start()
            return first, await key_hashes.finish_key_hashes(engine)
        finally:
            await engine.dispose()
    return asyncio.run(run())


def _state(db):
    with db.connect() as conn:
        return key_hashes._read(conn)


def ensure_column(db):
    """A held row would also keep the column from being added, and the step would stop there."""
    with db.begin() as conn:
        conn.execute(text("ALTER TABLE api_tokens ADD COLUMN token_hash VARCHAR(64)"))


def test_an_older_transaction_that_ends_in_time_leaves_nothing_undone(db, pg_async_url):
    older = _Holder(db, *OLDER)
    first, left = _migrate(pg_async_url, older.let_go, 1.0)
    assert first == KeyHashes(0, "INVALID")
    assert left == DONE == _state(db)


def test_an_older_transaction_that_stays_is_reported(db, pg_async_url):
    older = _Holder(db, *OLDER)
    try:
        _, left = _migrate(pg_async_url)
        assert left.rows_left == 0 and left.index in ("INVALID", "missing")
    finally:
        older.let_go()
    assert _migrate(pg_async_url)[1] == DONE


def test_a_row_let_go_in_time_gets_its_hash(db, pg_async_url):
    ensure_column(db)
    row = _Holder(db, *ONE_ROW)
    first, left = _migrate(pg_async_url, row.let_go, 1.0)
    assert first.rows_left == 1
    assert left == DONE == _state(db)


def test_a_row_that_stays_held_is_counted(db, pg_async_url):
    ensure_column(db)
    row = _Holder(db, *ONE_ROW)
    try:
        _, left = _migrate(pg_async_url)
        assert left.rows_left == 1
    finally:
        row.let_go()
    assert _migrate(pg_async_url)[1] == DONE


def test_nobody_waits_while_it_tries_and_no_lock_is_held_in_a_pause(db, pg_async_url):
    older = _Holder(db, *OLDER)
    slowest, stop = [0.0], threading.Event()

    def others():
        while not stop.is_set():
            start = time.monotonic()
            with db.begin() as conn:
                conn.execute(text("SELECT token FROM api_tokens")).all()
                conn.execute(text("UPDATE api_tokens SET last_used_at = now() WHERE token = 'vxa_bot_1'"))
            slowest[0] = max(slowest[0], time.monotonic() - start)
            time.sleep(0.02)

    locks = []

    async def run():
        async def pause(seconds):
            with db.connect() as conn:
                locks.append(conn.execute(text(
                    "SELECT count(*) FROM pg_locks l JOIN pg_stat_activity a USING (pid) "
                    "WHERE a.application_name = 'migration-step'")).scalar())
            await asyncio.sleep(seconds)
        engine = create_async_engine(pg_async_url, pool_size=1, max_overflow=0,
                                     connect_args={"server_settings": {"application_name": "migration-step"}})
        try:
            await ensure_schema(engine, Base)
            thread = threading.Thread(target=others)
            thread.start()
            try:
                return await key_hashes.finish_key_hashes(engine, sleep=pause)
            finally:
                stop.set()
                thread.join()
        finally:
            await engine.dispose()

    try:
        assert not asyncio.run(run()).complete
    finally:
        older.let_go()
    assert len(locks) >= 2 and set(locks) == {0}
    assert slowest[0] < 0.25, f"somebody waited {slowest[0]:.2f}s"
