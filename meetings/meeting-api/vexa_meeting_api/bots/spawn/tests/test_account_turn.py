"""Starts of one account wait for each other in the process before they take a database connection, so a burst
of them holds one connection of the pool, not one each while they wait for the account's lock. OFFLINE: the
sessions are stand-ins that count how many are open and hold the first one inside the account's lock."""
from __future__ import annotations

import asyncio

import pytest

from vexa_meeting_api.bots.spawn.errors import StartsBusy
from vexa_meeting_api.bots.spawn.sql import seats as sql_seats
from vexa_meeting_api.bots.spawn.sql.seats import SqlSeats


class _Sessions:
    """A session factory: every session waits at its first statement until ``go`` is set."""

    def __init__(self):
        self.open = self.most = 0
        self.go = asyncio.Event()
        self.statements: list[str] = []

    def __call__(self):
        return _Session(self)


class _Session:
    def __init__(self, sessions):
        self._s = sessions

    async def __aenter__(self):
        self._s.open += 1
        self._s.most = max(self._s.most, self._s.open)
        return self

    async def __aexit__(self, *exc):
        self._s.open -= 1

    async def execute(self, statement, *args, **kwargs):
        self._s.statements.append(str(statement))
        await self._s.go.wait()
        raise RuntimeError("the test ends here")

    async def rollback(self):
        pass


def _start(seats, user_id):
    return seats.create_meeting_guarded(user_id=user_id, platform="google_meet", native_meeting_id="abc-defg-hij",
                                        data={}, max_concurrent=5)


def test_a_burst_of_one_accounts_starts_holds_one_connection():
    async def go():
        sessions = _Sessions()
        seats = SqlSeats(sessions)
        burst = [asyncio.create_task(_start(seats, 7)) for _ in range(6)]
        other = asyncio.create_task(_start(seats, 8))
        await asyncio.sleep(0.05)
        assert sessions.open == 2          # one of account 7's starts, and account 8's
        sessions.go.set()
        for task in [*burst, other]:
            with pytest.raises(RuntimeError):
                await task
        assert sessions.most == 2 and sql_seats._turns == {}

    asyncio.run(go())


def test_a_start_that_waits_too_long_for_its_turn_is_busy(monkeypatch):
    monkeypatch.setattr(sql_seats, "ACCOUNT_WAIT_S", 0.05)

    async def go():
        sessions = _Sessions()
        seats = SqlSeats(sessions)
        first = asyncio.create_task(_start(seats, 7))
        await asyncio.sleep(0.01)
        with pytest.raises(StartsBusy):
            await _start(seats, 7)
        sessions.go.set()
        with pytest.raises(RuntimeError):
            await first
        assert sql_seats._turns == {}

    asyncio.run(go())


def _ms(statement: str) -> int:
    """The milliseconds a ``SET LOCAL lock_timeout`` statement sets."""
    value = statement.split("'")[1]
    return int(value[:-2]) if value.endswith("ms") else int(value[:-1]) * 1000


def test_the_database_lock_waits_only_what_is_left_of_the_start_s_wait(monkeypatch):
    monkeypatch.setattr(sql_seats, "ACCOUNT_WAIT_S", 1.0, raising=False)

    async def go():
        sessions = _Sessions()
        seats = SqlSeats(sessions)
        first = asyncio.create_task(_start(seats, 7))
        await asyncio.sleep(0.01)
        second = asyncio.create_task(_start(seats, 7))
        await asyncio.sleep(0.4)                  # the second start waits its turn behind the first
        sessions.go.set()
        for task in (first, second):
            with pytest.raises(RuntimeError):
                await task
        waits = [_ms(s) for s in sessions.statements if "lock_timeout" in s]
        assert len(waits) == 2 and waits[0] > 900 and waits[1] <= 600, waits

    asyncio.run(go())
