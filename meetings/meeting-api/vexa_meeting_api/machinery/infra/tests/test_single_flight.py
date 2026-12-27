"""Single-flight sweep guard (#637, A3) — offline unit lane for the cross-replica lock mechanism.

The real ``pg_try_advisory_lock`` behavior is proven in the compose/helm leg (A1); the offline suite
has no Postgres, so this lane drives the guard's contract with a hand-authored ``FakeAdvisoryLock``
(a dict-backed ``try_lock(key)->bool`` / ``unlock(key)``). Two concurrent guarded coroutines share
ONE lock and one counter: the winner's body runs, the loser's does NOT (counter == 1, not 2); after
the winner releases, a later tick by the loser DOES run (counter == 2). The negative control shows
that calling the bodies directly (no guard) yields counter == 2 — the guard, not chance, halves it.

Also asserts the disjoint-keyspace fork: the sweep lock key is a single 64-bit
``(SWEEP_LOCK_CLASSID << 32) | crc32(loop_name)`` value taken via the **single-arg**
``pg_try_advisory_lock(bigint)`` form — disjoint from the small per-user
``pg_advisory_xact_lock(:user_id)`` locks. (The earlier two-arg ``(classid, objid)`` form was the
#637 witness regression: crc32 overflowed signed int4 → bound as bigint → ``pg_try_advisory_lock(
int4, bigint)`` doesn't exist.) The REAL SQL is now exercised too: a real-Postgres conformance test
runs when ``MEETING_API_TEST_DATABASE_URL`` is set — the offline lane alone let that mismatch slip to
the live witness.
"""
from __future__ import annotations

import asyncio
import os
import types

import pytest

from vexa_meeting_api.machinery.infra.single_flight import (
    SWEEP_LOCK_CLASSID,
    run_single_flight,
    sweep_lock_key,
)


class FakeAdvisoryLock:
    """Dict-backed stand-in for a session-level Postgres advisory lock.

    ``try_lock`` returns ``True`` only if no one currently holds ``key`` (mirroring
    ``pg_try_advisory_lock`` — non-blocking, immediate ``false`` when contended). An ``await
    asyncio.sleep(0)`` yields the event loop so a second coroutine can interleave, reproducing the
    two-replicas-contend-the-same-tick race without a real DB.
    """

    def __init__(self):
        self.held: set[int] = set()
        self.try_calls: list[int] = []

    async def try_lock(self, key: int) -> bool:
        self.try_calls.append(key)
        await asyncio.sleep(0)  # yield: let the other guarded coroutine reach its own try_lock
        if key in self.held:
            return False
        self.held.add(key)
        return True

    async def unlock(self, key: int) -> None:
        self.held.discard(key)


KEY = sweep_lock_key("calendar-sync")


async def test_loser_body_does_not_run_under_contention():
    """Two guarded coroutines, one lock, one counter → exactly one body runs (counter == 1)."""
    lock = FakeAdvisoryLock()
    counter = {"n": 0}
    ran: list[bool] = []

    async def body():
        # Hold across a yield so the second coroutine's try_lock definitely lands while held.
        await asyncio.sleep(0)
        counter["n"] += 1

    async def guarded():
        ran.append(await run_single_flight(lock, KEY, body))

    await asyncio.gather(guarded(), guarded())

    assert counter["n"] == 1, "the loser's body must NOT run — single-flight, not once-per-replica"
    assert sorted(ran) == [False, True], "exactly one guarded call ran the body; the other skipped"
    assert lock.held == set(), "the winner released the lock in its finally"


async def test_loser_runs_on_a_later_uncontended_tick():
    """After the winner releases, a later tick by the (former) loser DOES run — no permanent skip."""
    lock = FakeAdvisoryLock()
    counter = {"n": 0}

    async def body():
        await asyncio.sleep(0)  # hold the lock across a yield so the contended tick truly contends
        counter["n"] += 1

    # Tick 1: contended → one body runs.
    await asyncio.gather(
        run_single_flight(lock, KEY, body),
        run_single_flight(lock, KEY, body),
    )
    assert counter["n"] == 1

    # Tick 2: uncontended (lock free) → the body runs again (the guard is not a one-shot latch).
    ran = await run_single_flight(lock, KEY, body)
    assert ran is True
    assert counter["n"] == 2


async def test_negative_control_no_guard_both_bodies_run():
    """RED analogue: call the bodies directly (guard removed) → counter == 2 (both replicas ran)."""
    counter = {"n": 0}

    async def body():
        await asyncio.sleep(0)
        counter["n"] += 1

    await asyncio.gather(body(), body())
    assert counter["n"] == 2, "without the guard both replicas' bodies run — this is the doubled work"


async def test_none_lock_degrades_to_run_the_tick():
    """Lite / no PG (session_factory is None → lock is None): the guard runs the body, never skips."""
    counter = {"n": 0}

    async def body():
        counter["n"] += 1

    ran = await run_single_flight(None, KEY, body)
    assert ran is True and counter["n"] == 1


async def test_body_exception_releases_lock():
    """A body that raises still releases the lock (finally) so the next tick can acquire it."""
    lock = FakeAdvisoryLock()

    async def boom():
        raise RuntimeError("tick blew up")

    with pytest.raises(RuntimeError):
        await run_single_flight(lock, KEY, boom)
    assert lock.held == set(), "the lock is released even when the body raises"


def test_sweep_key_disjoint_from_user_locks():
    """The 64-bit sweep key ((SWEEP_LOCK_CLASSID << 32) | crc32) can't collide with the small
    per-user single-arg locks — the namespace lives in the high 32 bits, above any user-id."""
    # Both use the single-arg pg_try/advisory_lock(bigint) space now; disjointness comes from the
    # SWP\0 namespace in the high 32 bits (user-ids are small, high bits 0).
    assert isinstance(SWEEP_LOCK_CLASSID, int)
    keys = {name: sweep_lock_key(name) for name in
            ("db-writer", "webhook-drain", "stop-reconcile", "auto-join", "calendar-sync")}
    assert len(set(keys.values())) == len(keys), "each loop hashes to a distinct objid (no collision)"
    assert sweep_lock_key("calendar-sync") == sweep_lock_key("calendar-sync"), "stable per loop name"


# ── #637 witness regression: the real advisory-lock contract (offline shape + real-PG conformance) ──

INT8_MAX = 2**63 - 1


def test_sweep_lock_key_is_valid_positive_int8():
    """Every sweep key must be a POSITIVE signed int8 (Postgres ``bigint``). The old objid was
    ``crc32(loop_name)`` alone — which overflows signed int4 for names whose hash exceeds 2**31, and
    in the two-arg form bound as bigint → ``pg_try_advisory_lock(int4, bigint)`` (the witness bug).
    Packing the namespace into the high 32 bits makes the key a well-formed bigint for every name."""
    names = ["segment-consumer", "db-writer", "webhook-drain", "stop-reconcile", "auto-join",
             "calendar-sync", "", "x" * 300, "é-loop-ÿ"]
    keys = [sweep_lock_key(n) for n in names]
    for n, k in zip(names, keys):
        assert 0 < k <= INT8_MAX, f"sweep_lock_key({n!r}) = {k} is not a positive int8"
        assert (k >> 32) == SWEEP_LOCK_CLASSID, f"{n!r}: namespace not in the high 32 bits"
    assert len(set(keys)) == len(set(names)), "distinct loop names must map to distinct keys"


async def test_pg_advisory_lock_issues_single_arg_bigint_sql():
    """``PgAdvisoryLock`` must issue the SINGLE-arg ``pg_try_advisory_lock(cast(:key as bigint))`` —
    NOT the two-arg ``(:cls, :obj)`` form that failed on real Postgres at the v0.12.5 witness.
    Needs SQLAlchemy (the lock builds the statement with it); the offline lane lacks it, which is
    part of why the two-arg form reached the live witness — so this runs wherever SQLAlchemy is."""
    pytest.importorskip("sqlalchemy")
    from vexa_meeting_api.machinery.infra.single_flight import PgAdvisoryLock

    executed: list[str] = []

    class _Result:
        def scalar(self):
            return True

    class _Conn:
        async def execution_options(self, **kw):
            executed.append(f"isolation_level={kw.get('isolation_level')}")
            return self

        async def execute(self, stmt, *a, **k):
            executed.append(str(stmt))
            return _Result()

        async def close(self):
            return None

    class _Engine:
        async def connect(self):
            return _Conn()

    lock = PgAdvisoryLock(types.SimpleNamespace(kw={"bind": _Engine()}))
    key = sweep_lock_key("calendar-sync")
    assert await lock.try_lock(key) is True
    await lock.unlock(key)
    sql = " ".join(executed).lower()
    assert "pg_try_advisory_lock(cast(:key as bigint))" in sql, f"not single-arg bigint: {sql}"
    assert "pg_advisory_unlock(cast(:key as bigint))" in sql
    assert ":cls" not in sql and ":obj" not in sql, "the two-arg (classid, objid) form must be gone"
    assert executed[0] == "isolation_level=AUTOCOMMIT", "the guard must hold no transaction open"


@pytest.mark.skipif(
    not os.getenv("MEETING_API_TEST_DATABASE_URL"),
    reason="real-Postgres conformance for the advisory lock; set MEETING_API_TEST_DATABASE_URL to run",
)
async def test_pg_advisory_lock_runs_on_real_postgres():
    """Fake-conformance guard (the class the witness caught): run the ACTUAL advisory-lock SQL against
    a REAL Postgres. ``FakeAdvisoryLock`` never executes it, so the ``(int4, bigint)`` mismatch was
    invisible until a live meeting. Here ``try_lock`` executes the real ``pg_try_advisory_lock`` — the
    witness bug would raise ``UndefinedFunctionError`` on this line — and contention/release behave."""
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from vexa_meeting_api.machinery.infra.single_flight import PgAdvisoryLock

    engine = create_async_engine(os.environ["MEETING_API_TEST_DATABASE_URL"])
    try:
        sf = async_sessionmaker(engine, expire_on_commit=False)
        holder, contender = PgAdvisoryLock(sf), PgAdvisoryLock(sf)
        key = sweep_lock_key("calendar-sync")
        assert await holder.try_lock(key) is True       # runs the real SQL (bug would raise here)
        assert await contender.try_lock(key) is False    # contended: session-level lock is held
        await holder.unlock(key)
        assert await contender.try_lock(key) is True     # released -> now acquirable
        await contender.unlock(key)
        await holder.close()
        await contender.close()
    finally:
        await engine.dispose()


@pytest.mark.parametrize("fault", [ConnectionError("gone"), asyncio.CancelledError()])
async def test_a_failed_release_drops_the_connection_that_holds_the_lock(fault):
    """The release failed, so the session still holds the lock. Back in the pool, the connection would keep
    it, and every replica would skip the loop for as long as that connection lives."""
    pytest.importorskip("sqlalchemy")
    from vexa_meeting_api.machinery.infra.single_flight import PgAdvisoryLock

    done: list[str] = []

    class _Result:
        def scalar(self):
            return True

    class _Conn:
        async def execution_options(self, **kw):
            return self

        async def execute(self, stmt, *a, **k):
            if "unlock" in str(stmt):
                raise fault
            return _Result()

        async def invalidate(self):
            done.append("invalidate")

        async def close(self):
            done.append("close")

    class _Engine:
        async def connect(self):
            return _Conn()

    lock = PgAdvisoryLock(types.SimpleNamespace(kw={"bind": _Engine()}))
    key = sweep_lock_key("webhook-drain")
    assert await lock.try_lock(key) is True
    if isinstance(fault, Exception):
        await lock.unlock(key)
    else:
        with pytest.raises(asyncio.CancelledError):
            await lock.unlock(key)
    assert done == ["invalidate", "close"]


@pytest.mark.parametrize("fault", [ConnectionError("gone"), asyncio.CancelledError()])
async def test_a_lock_whose_answer_was_lost_drops_its_connection(fault):
    """The server may have taken the lock before its answer was lost; back in the pool, the connection would
    keep it."""
    pytest.importorskip("sqlalchemy")
    from vexa_meeting_api.machinery.infra.single_flight import PgAdvisoryLock

    done: list[str] = []

    class _Conn:
        async def execution_options(self, **kw):
            return self

        async def execute(self, stmt, *a, **k):
            raise fault

        async def invalidate(self):
            done.append("invalidate")

        async def close(self):
            done.append("close")

    class _Engine:
        async def connect(self):
            return _Conn()

    lock = PgAdvisoryLock(types.SimpleNamespace(kw={"bind": _Engine()}))
    with pytest.raises(type(fault)):
        await lock.try_lock(sweep_lock_key("webhook-drain"))
    assert done == ["invalidate", "close"]


@pytest.mark.parametrize("fault", [None, ConnectionError("gone"), asyncio.CancelledError()])
async def test_a_transaction_lock_ends_with_its_transaction(fault):
    """It is never given back by a statement of its own, which a pooler could answer on another connection; a
    transaction that does not end takes its connection with it."""
    pytest.importorskip("sqlalchemy")
    from vexa_meeting_api.machinery.infra.single_flight import PgTransactionLock

    done: list[str] = []

    class _Result:
        def scalar(self):
            return True

    class _Conn:
        async def execute(self, stmt, *a, **k):
            done.append(str(stmt))
            return _Result()

        async def rollback(self):
            done.append("rollback")
            if fault is not None:
                raise fault

        async def invalidate(self):
            done.append("invalidate")

        async def close(self):
            done.append("close")

    class _Engine:
        async def connect(self):
            return _Conn()

    lock = PgTransactionLock(types.SimpleNamespace(kw={"bind": _Engine()}))
    assert await lock.try_lock(5) is True
    if isinstance(fault, asyncio.CancelledError):
        with pytest.raises(asyncio.CancelledError):
            await lock.unlock(5)
    else:
        await lock.unlock(5)
    assert done == ["SELECT pg_try_advisory_xact_lock(cast(:key as bigint))", "rollback",
                    *(["invalidate"] if fault is not None else []), "close"]


class _OneConnection:
    """An engine that counts its connections; ``answer`` gives a statement's scalar or raises."""

    def __init__(self, answer=lambda sql: True):
        self.opened, self.done, self.answer = 0, [], answer

    async def connect(self):
        self.opened += 1
        return self

    async def execution_options(self, **kw):
        return self

    async def execute(self, stmt, *a, **k):
        await asyncio.sleep(0)
        got = self.answer(str(stmt))
        return types.SimpleNamespace(scalar=lambda: got)

    async def invalidate(self):
        self.done.append("invalidate")

    async def close(self):
        self.done.append("close")


async def test_every_lock_is_held_on_one_connection():
    """A connection for each lock took the whole pool when the loops started together."""
    pytest.importorskip("sqlalchemy")
    from vexa_meeting_api.machinery.infra.single_flight import PgAdvisoryLock

    engine = _OneConnection()
    lock = PgAdvisoryLock(types.SimpleNamespace(kw={"bind": engine}))
    assert await asyncio.gather(*(lock.try_lock(n) for n in range(20))) == [True] * 20
    assert engine.opened == 1
    assert await lock.try_lock(3) is False, "one session is given its own lock twice; the guard is not"
    await lock.unlock(3)
    assert await lock.try_lock(3) is True
    await lock.close()
    assert engine.done == ["invalidate", "close"]


async def test_a_lost_connection_loses_its_locks_and_the_next_ask_opens_another():
    pytest.importorskip("sqlalchemy")
    from vexa_meeting_api.machinery.infra.single_flight import PgAdvisoryLock

    fault: list[Exception] = []

    def answer(sql):
        if fault:
            raise fault.pop()
        return True

    engine = _OneConnection(answer)
    lock = PgAdvisoryLock(types.SimpleNamespace(kw={"bind": engine}))
    assert await lock.try_lock(1) and await lock.try_lock(2)
    fault.append(ConnectionError("gone"))
    await lock.unlock(1)
    await lock.unlock(2)
    assert engine.done == ["invalidate", "close"], "a lock that went with its connection is not released again"
    assert await lock.try_lock(1) is True
    assert engine.opened == 2


@pytest.mark.skipif(
    not os.getenv("MEETING_API_TEST_DATABASE_URL"),
    reason="needs a real Postgres; set MEETING_API_TEST_DATABASE_URL to run",
)
async def test_loops_that_start_together_leave_the_pool_to_their_bodies():
    """More loops than connections, all at once, each body asking the database: none waits for the pool's
    time limit, and a request beside them is answered."""
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from vexa_meeting_api.machinery.infra.single_flight import PgAdvisoryLock

    engine = create_async_engine(os.environ["MEETING_API_TEST_DATABASE_URL"], pool_size=3, max_overflow=0,
                                 pool_timeout=5)
    lock = PgAdvisoryLock(async_sessionmaker(engine))

    async def ask():
        async with engine.connect() as conn:
            assert (await conn.execute(text("SELECT 1"))).scalar() == 1

    try:
        loops = [run_single_flight(lock, sweep_lock_key(f"loop-{n}"), ask) for n in range(12)]
        assert await asyncio.wait_for(asyncio.gather(*loops), 4) == [True] * 12
        await asyncio.wait_for(ask(), 1)
    finally:
        await lock.close()
        await engine.dispose()


@pytest.mark.skipif(
    not os.getenv("MEETING_API_TEST_DATABASE_URL"),
    reason="needs a real Postgres; set MEETING_API_TEST_DATABASE_URL to run",
)
async def test_when_the_lock_connection_breaks_the_other_replica_takes_the_loops():
    """The server gives the locks back with the connection. The other replica takes them at its next ask; the
    first one's bodies end without an error of the lock, and it asks again on a new connection."""
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from vexa_meeting_api.machinery.infra.single_flight import PgAdvisoryLock

    engine = create_async_engine(os.environ["MEETING_API_TEST_DATABASE_URL"])
    first, second = PgAdvisoryLock(async_sessionmaker(engine)), PgAdvisoryLock(async_sessionmaker(engine))
    a, b = sweep_lock_key(f"a-{os.getpid()}"), sweep_lock_key(f"b-{os.getpid()}")
    try:
        assert await first.try_lock(a) and await first.try_lock(b)
        assert not await second.try_lock(a) and not await second.try_lock(b)
        async with engine.connect() as admin:
            await admin.execute(text("SELECT pg_terminate_backend(pid) FROM pg_locks WHERE locktype = 'advisory' "
                                     "AND ((classid::bigint << 32) | objid::bigint) = :key").bindparams(key=a))
        for _ in range(50):
            if await second.try_lock(a):
                break
            await asyncio.sleep(0.1)
        else:
            pytest.fail("the lock did not come free with its connection")
        assert await second.try_lock(b) is True
        await first.unlock(a)
        await first.unlock(b)
        assert await first.try_lock(a) is False, "the other replica has it now"
        await second.unlock(a)
        assert await first.try_lock(a) is True
    finally:
        await first.close()
        await second.close()
        await engine.dispose()


class _Wire:
    """A TCP proxy to the test's Postgres. ``silence()``: the open connections stay open and carry nothing more,
    as when packets are dropped; new ones work. ``slow``: the seconds each message to the server is held up."""

    def __init__(self, host: str, port: int):
        self._to, self._pipes, self.slow = (host, port), [], 0.0

    async def __aenter__(self):
        self._server = await asyncio.start_server(self._accept, "127.0.0.1", 0)
        self.port = self._server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *_):
        self._server.close()
        for task, writer in self._pipes:
            task.cancel()
            writer.close()

    def silence(self) -> None:
        for task, _ in self._pipes:
            task.cancel()

    async def _accept(self, reader, writer):
        up_reader, up_writer = await asyncio.open_connection(*self._to)
        for source, sink in ((reader, up_writer), (up_reader, writer)):
            self._pipes.append((asyncio.create_task(self._carry(source, sink)), sink))

    async def _carry(self, source, sink):
        asks = sink.get_extra_info("peername")[1] == self._to[1]
        while data := await source.read(65536):
            if asks and self.slow:
                await asyncio.sleep(self.slow)
            sink.write(data)
            await sink.drain()
        sink.close()


@pytest.mark.skipif(
    not os.getenv("MEETING_API_TEST_DATABASE_URL"),
    reason="needs a real Postgres; set MEETING_API_TEST_DATABASE_URL to run",
)
async def test_a_silent_lock_connection_holds_the_loops_for_one_ask_only():
    """The connection neither answers nor breaks. Fifteen loops stand behind it: all skip one tick, and the next
    tick runs on a new connection."""
    import time

    from sqlalchemy.engine import make_url
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from vexa_meeting_api.machinery.infra.single_flight import DROP_SEC, PgAdvisoryLock

    url = make_url(os.environ["MEETING_API_TEST_DATABASE_URL"])
    async with _Wire(url.host, url.port or 5432) as wire:
        engine = create_async_engine(url.set(host="127.0.0.1", port=wire.port))
        lock = PgAdvisoryLock(async_sessionmaker(engine), ask_sec=1.0)
        keys = [sweep_lock_key(f"silent-{n}-{os.getpid()}") for n in range(15)]
        try:
            assert await lock.try_lock(keys[0])     # one loop is in the middle of its pass
            wire.silence()
            began = time.monotonic()
            ticks = await asyncio.wait_for(
                asyncio.gather(*(lock.try_lock(key) for key in keys[1:]), return_exceptions=True), 20)
            assert all(isinstance(tick, TimeoutError) for tick in ticks), ticks
            await asyncio.wait_for(lock.unlock(keys[0]), 5)
            assert await asyncio.wait_for(lock.try_lock(keys[1]), 5) is True
            assert time.monotonic() - began < 1.0 + DROP_SEC + 2
            await lock.unlock(keys[1])
        finally:
            await asyncio.wait_for(lock.close(), 5)
            await engine.dispose()


@pytest.mark.skipif(
    not os.getenv("MEETING_API_TEST_DATABASE_URL"),
    reason="needs a real Postgres; set MEETING_API_TEST_DATABASE_URL to run",
)
async def test_a_slow_database_loses_no_lock_and_doubles_no_pass():
    """Two replicas, fifteen loops each, and a database whose answers are slow, so the queue for the lock
    connection is longer than the limit of one ask. A loop may skip a tick; no connection is dropped, and no
    loop runs on both replicas at once."""
    from sqlalchemy.engine import make_url
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from vexa_meeting_api.machinery.infra.single_flight import PgAdvisoryLock

    url = make_url(os.environ["MEETING_API_TEST_DATABASE_URL"])
    async with _Wire(url.host, url.port or 5432) as wire:
        engines = [create_async_engine(url.set(host="127.0.0.1", port=wire.port)) for _ in range(2)]
        locks = [PgAdvisoryLock(async_sessionmaker(engine), ask_sec=0.6) for engine in engines]
        running, passes, doubled = {}, 0, 0

        async def replica(lock, loop):
            async def body():
                nonlocal passes, doubled
                doubled += running.get(loop, 0)
                running[loop] = running.get(loop, 0) + 1
                await asyncio.sleep(1.0)
                running[loop] -= 1
                passes += 1

            while True:
                try:
                    await run_single_flight(lock, sweep_lock_key(f"slow-{loop}-{os.getpid()}"), body)
                except TimeoutError:
                    pass
                await asyncio.sleep(0.05)

        tasks = []
        try:
            for lock in locks:
                assert await lock.try_lock(1) is (lock is locks[0])
            opened = [lock._conn for lock in locks]
            wire.slow = 0.1
            tasks = [asyncio.create_task(replica(lock, loop)) for lock in locks for loop in range(15)]
            await asyncio.sleep(8)
            assert [lock._conn for lock in locks] == opened, "a slow answer dropped a healthy connection"
            assert doubled == 0
            assert passes > 0
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            wire.slow = 0.0
            for lock, engine in zip(locks, engines):
                await lock.close()
                await engine.dispose()
