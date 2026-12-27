"""One runner per interval across replicas: a background loop's tick runs on the replica that holds its lock.

Every replica starts the same loops. A tick is wrapped in a Postgres session-level advisory lock named
for the loop; the replica that gets it runs the tick, the others skip that interval. A replica that
dies mid-tick drops the lock with its connection.
"""
from __future__ import annotations

import binascii
import logging
from typing import Awaitable, Callable, Optional, Protocol

log = logging.getLogger("meeting_api.sweeps.single_flight")

#: "SWP\0", the high 32 bits of every loop's lock key. The per-user locks use small ids in the same
#: single-argument keyspace, so no loop's key can equal one of theirs.
SWEEP_LOCK_CLASSID = 0x53575000  # below 2**31, so a key is a positive bigint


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
    """``AdvisoryLock`` on Postgres, over the engine a session factory is bound to.

    The lock is held on an autocommit connection, idle outside any transaction: ``CREATE INDEX
    CONCURRENTLY`` waits for every older transaction, and a held guard must not be what it waits for.
    """

    def __init__(self, session_factory):
        self._engine = _engine_of(session_factory)
        self._held: dict[int, object] = {}  # key -> open AsyncConnection holding the lock

    async def try_lock(self, key: int) -> bool:
        """Whether the lock was taken. When the ask fails, the connection is invalidated, not given back to
        the pool: the server may have taken the lock before the answer was lost."""
        from sqlalchemy import bindparam, text

        conn = await self._engine.connect()
        try:
            conn = await conn.execution_options(isolation_level="AUTOCOMMIT")
            got = (
                await conn.execute(
                    text("SELECT pg_try_advisory_lock(cast(:key as bigint))").bindparams(
                        bindparam("key", key)
                    )
                )
            ).scalar()
        except BaseException:
            await conn.invalidate()
            await conn.close()
            raise
        if not got:
            await conn.close()
            return False
        self._held[key] = conn
        return True

    async def unlock(self, key: int) -> None:
        """Release and close. When the release fails the connection is invalidated, not given back to the
        pool: it still holds the lock, and a pooled connection keeps it for as long as it lives."""
        conn = self._held.pop(key, None)
        if conn is None:
            return
        try:
            from sqlalchemy import bindparam, text

            await conn.execute(
                text("SELECT pg_advisory_unlock(cast(:key as bigint))").bindparams(
                    bindparam("key", key)
                )
            )
        except BaseException as e:
            await conn.invalidate()
            if not isinstance(e, Exception):
                raise
            log.warning("advisory unlock failed for key %s; its connection is dropped", key, exc_info=True)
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
