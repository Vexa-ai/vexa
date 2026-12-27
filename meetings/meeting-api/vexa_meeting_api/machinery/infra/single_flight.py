"""One runner per interval across replicas: a background loop's tick runs on the replica that holds its lock.

Every replica starts the same loops. A tick is wrapped in a Postgres session-level advisory lock named
for the loop; the replica that gets it runs the tick, the others skip that interval. A replica that
dies mid-tick drops the lock with its connection.
"""
from __future__ import annotations

import asyncio
import binascii
import logging
from typing import Awaitable, Callable, Optional, Protocol

log = logging.getLogger("meeting_api.sweeps.single_flight")

#: "SWP\0", the high 32 bits of every loop's lock key. The per-user locks use small ids in the same
#: single-argument keyspace, so no loop's key can equal one of theirs.
SWEEP_LOCK_CLASSID = 0x53575000  # below 2**31, so a key is a positive bigint

#: How long one ask of the lock connection may take before the connection is dropped, and how long a loop waits for
#: its turn to ask before it skips the tick. Every loop of the process stands behind this one connection, so one that
#: neither answers nor breaks must not hold them. Well over the answer of a slow database: dropping the connection
#: gives up every lock of the process, and another replica then starts the same loops beside the bodies under way.
ASK_SEC = 20.0
#: How long the end of a connection may take that no longer answers.
DROP_SEC = 3.0
#: The server's side of the same silence. It keeps the locks of a client that vanished without a goodbye until its
#: own TCP finds out, two hours by the usual settings, and no replica runs those loops meanwhile. So the lock
#: connection has the server look after 10 idle seconds, and give up after 3 unanswered looks or 20 seconds.
SERVER_LOOKS = ("SELECT set_config('tcp_keepalives_idle', '10', false), set_config('tcp_keepalives_interval', '5', false), "
                "set_config('tcp_keepalives_count', '3', false), set_config('tcp_user_timeout', '20000', false)")


def sweep_lock_key(loop_name: str) -> int:
    """The loop's 64-bit lock key: ``SWEEP_LOCK_CLASSID`` high, ``crc32(loop_name)`` low.

    One bigint on purpose: the two-argument lock takes two int4, and a crc32 does not fit one.
    """
    return (SWEEP_LOCK_CLASSID << 32) | binascii.crc32(loop_name.encode("utf-8"))


class AdvisoryLock(Protocol):
    """What the guard needs: take a lock without waiting, and give it back."""

    async def try_lock(self, key: int) -> bool: ...

    async def unlock(self, key: int) -> None: ...


async def run_single_flight(
    lock: Optional[AdvisoryLock],
    key: int,
    body: Callable[[], Awaitable[None]],
) -> bool:
    """Run ``body()`` at most once per interval across replicas; say whether it ran here.

    With no lock (one replica, no Postgres) the body always runs: the guard never turns into skipping
    all work.
    """
    if lock is None:
        await body()
        return True
    if not await lock.try_lock(key):
        return False
    try:
        await body()
        return True
    finally:
        await lock.unlock(key)


class InProcessLock:
    """``AdvisoryLock`` where one process is all there is: no Postgres, the in-memory app."""

    def __init__(self) -> None:
        self._held: set[int] = set()

    async def try_lock(self, key: int) -> bool:
        if key in self._held:
            return False
        self._held.add(key)
        return True

    async def unlock(self, key: int) -> None:
        self._held.discard(key)


class PgAdvisoryLock:
    """``AdvisoryLock`` on Postgres, over the engine a session factory is bound to. Every lock this object
    holds is held on one connection of the pool.

    One, because a body needs connections of its own: with a connection for each lock, the loops that all
    start with the process took the whole pool for their locks, and then every body, and every request,
    waited for a connection until the pool's time limit.

    The connection is in autocommit, idle outside any transaction: ``CREATE INDEX CONCURRENTLY`` waits for
    every older transaction, and a held guard must not be what it waits for.

    When it breaks, or one ask of it takes longer than ``ask_sec``, it is dropped for good: that loop skips its
    tick, and the next ask opens another. Its locks are lost with it: bodies under way finish, and another replica
    may run the same loops beside them. A loop whose turn does not come within ``ask_sec`` skips its tick too, but
    drops nothing: many slow answers are not a silent connection.
    """

    def __init__(self, session_factory, *, ask_sec: float = ASK_SEC):
        self._engine = _engine_of(session_factory)
        self._ask_sec = ask_sec
        self._conn = None               # the open AsyncConnection that holds the locks
        self._held: set[int] = set()    # what it holds; a session is given a lock it already has again
        self._turn = asyncio.Lock()     # a connection answers one statement at a time

    async def try_lock(self, key: int) -> bool:
        """Whether the lock was taken. When the ask fails or takes too long, the connection is invalidated, not
        given back to the pool: the server may have taken the lock before the answer was lost."""
        async with asyncio.timeout(self._ask_sec):
            await self._turn.acquire()
        try:
            if key in self._held:
                return False
            if self._conn is None:
                async with asyncio.timeout(self._ask_sec):
                    self._conn = await self._open()
            got = await self._ask("SELECT pg_try_advisory_lock(cast(:key as bigint))", key)
            if got:
                self._held.add(key)
            return bool(got)
        finally:
            self._turn.release()

    async def unlock(self, key: int) -> None:
        """Release. When that fails the connection is invalidated, not given back to the pool: it still holds
        the lock, and a pooled connection keeps it for as long as it lives."""
        async with self._turn:
            if key not in self._held:
                return
            self._held.discard(key)
            try:
                await self._ask("SELECT pg_advisory_unlock(cast(:key as bigint))", key)
            except Exception:
                log.warning("advisory unlock failed for key %s; the loops' lock connection is dropped", key,
                            exc_info=True)

    async def close(self) -> None:
        """End the connection, and every lock with it. The next ``try_lock`` opens another."""
        async with self._turn:
            await self._forget()

    async def _open(self):
        from sqlalchemy import text

        conn = await self._engine.connect()
        try:
            await conn.execution_options(isolation_level="AUTOCOMMIT")
            await conn.execute(text(SERVER_LOOKS))
        except BaseException:
            await _drop(conn)
            raise
        return conn

    async def _ask(self, statement: str, key: int):
        from sqlalchemy import bindparam, text

        try:
            async with asyncio.timeout(self._ask_sec):
                return (await self._conn.execute(text(statement).bindparams(bindparam("key", key)))).scalar()
        except BaseException:
            await self._forget()
            raise

    async def _forget(self) -> None:
        conn, self._conn = self._conn, None
        self._held.clear()
        if conn is not None:
            await _drop(conn)


async def _drop(conn) -> None:
    """Close a connection for good: it does not go back to the pool."""
    try:
        async with asyncio.timeout(DROP_SEC):
            await conn.invalidate()
    except Exception:
        log.warning("the end of a lock connection did not finish", exc_info=True)
    finally:
        await conn.close()


class PgTransactionLock:
    """``AdvisoryLock`` on Postgres for a body of a few seconds: the lock belongs to an open transaction.

    A pooler in transaction mode (PgBouncer) keeps one server connection for a transaction, and may answer two
    statements outside one from two connections. So a lock of the session could be given back on a connection
    that never took it; this one ends with its transaction, on the connection that holds it.
    """

    def __init__(self, session_factory):
        self._engine = _engine_of(session_factory)
        self._held: dict[int, object] = {}  # key -> open AsyncConnection whose transaction holds the lock

    async def try_lock(self, key: int) -> bool:
        from sqlalchemy import bindparam, text

        conn = await self._engine.connect()
        try:
            got = (
                await conn.execute(
                    text("SELECT pg_try_advisory_xact_lock(cast(:key as bigint))").bindparams(
                        bindparam("key", key)
                    )
                )
            ).scalar()
        except BaseException:
            await conn.invalidate()
            await conn.close()
            raise
        if not got:
            await _end(conn, key)
            return False
        self._held[key] = conn
        return True

    async def unlock(self, key: int) -> None:
        conn = self._held.pop(key, None)
        if conn is not None:
            await _end(conn, key)


async def _end(conn, key: int) -> None:
    """End the connection's transaction and close it. When that fails the connection is invalidated: its
    transaction may be open still, and hold the lock."""
    try:
        await conn.rollback()
    except BaseException as e:
        await conn.invalidate()
        if not isinstance(e, Exception):
            raise
        log.warning("the transaction of lock %s did not end; its connection is dropped", key, exc_info=True)
    finally:
        await conn.close()


class SessionFactoryUnbound(ValueError):
    """The session factory given to a lock is bound to no engine."""


def _engine_of(session_factory):
    """The ``AsyncEngine`` an ``async_sessionmaker`` is bound to."""
    engine = getattr(session_factory, "kw", {}).get("bind")
    if engine is None:
        raise SessionFactoryUnbound("the lock needs a session factory bound to an async engine")
    return engine
