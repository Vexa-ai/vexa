"""The start, a renewed link and the end each write the room's notice; none undoes another, in any order."""
from __future__ import annotations

import asyncio
import os

import pytest

from vexa_meeting_api.machinery.infra.single_flight import InProcessLock
from vexa_meeting_api.meeting.calls import Calls, end, end_call_room, one_writer, record_meeting
from vexa_meeting_api.meeting.calls.deployment import NOTICES_AT_ONCE
from vexa_meeting_api.meeting.calls.errors import NoSuchCall
from vexa_meeting_api.meeting.calls.fakes import InMemoryCallRooms
from vexa_meeting_api.meeting.calls.join import link, look
from vexa_meeting_api.meeting.calls.livekit_tokens import LiveKitConfig
from vexa_meeting_api.meeting.calls.one_writer import NoticeBusy, notice_lock_key
from vexa_meeting_api.meeting.calls.start import prepare_call

CFG = LiveKitConfig(url="wss://calls.example.test", api_key="APIkey1", api_secret="s" * 32)
OWNER = 7


class _SlowRooms(InMemoryCallRooms):
    """A room service that lets every other task run between a read and the write that follows it."""

    async def read_metadata(self, room):
        notice = await super().read_metadata(room)
        await asyncio.sleep(0.01)
        return notice

    async def update_metadata(self, room, metadata):
        await asyncio.sleep(0.01)
        return await super().update_metadata(room, metadata)


class _Started:
    def __init__(self, calls, prepared):
        self.calls, self.prepared, self.room = calls, prepared, prepared.native_meeting_id
        self.row = {"id": 41, "user_id": OWNER, "platform": "vexa_call", "native_meeting_id": self.room,
                    "data": {"call": prepared.data}}

    def notice(self):
        return self.calls.rooms.rooms[self.room]["metadata"]

    def someone_stays(self):
        self.calls.rooms.rooms[self.room]["participants"] = [{"identity": "g:1", "permission": {}}]

    def name(self):
        return record_meeting(self.calls, self.prepared, 41)

    def renew(self):
        return link(self.calls, self.room, user_id=OWNER, renew=True)

    def end(self):
        return end_call_room(self.calls, self.row)


@pytest.fixture(autouse=True)
def short_waits(monkeypatch):
    monkeypatch.setattr(one_writer, "PAUSE_SEC", 0.005)


async def _call(rooms=None) -> _Started:
    calls = Calls(CFG, rooms or _SlowRooms())
    return _Started(calls, await prepare_call(calls, user_id=OWNER, session_id=None, transcribe=None))


async def _together(first, second):
    """`first` gets a little ahead, so that it has read the notice when `second` begins."""
    ahead = asyncio.ensure_future(first)
    await asyncio.sleep(0.005)
    return await asyncio.gather(ahead, second, return_exceptions=True)


async def test_a_link_renewed_while_the_call_starts_stays_the_only_link():
    for turn in (lambda c: (c.name(), c.renew()), lambda c: (c.renew(), c.name())):
        call = await _call()
        old = (await link(call.calls, call.room, user_id=OWNER, renew=False))["invite"]
        answers = await _together(*turn(call))
        new = next(a["invite"] for a in answers if isinstance(a, dict))
        assert call.notice()["meeting_id"] == 41
        assert await look(call.calls, call.room, invite=new)
        with pytest.raises(NoSuchCall):
            await look(call.calls, call.room, invite=old)


async def test_a_call_that_ended_stays_ended_whoever_writes_beside_it():
    for turn in (lambda c: (c.renew(), c.end()), lambda c: (c.end(), c.renew()),
                 lambda c: (c.name(), c.end()), lambda c: (c.end(), c.name())):
        call = await _call()
        call.someone_stays()
        invite = (await link(call.calls, call.room, user_id=OWNER, renew=False))["invite"]
        await _together(*turn(call))
        assert call.notice()["ended"] is True and call.notice()["meeting_id"] == 41
        with pytest.raises(NoSuchCall):
            await look(call.calls, call.room, invite=invite)


async def test_a_link_is_not_renewed_once_the_call_has_ended():
    call = await _call()
    call.someone_stays()
    _, answer = await _together(call.end(), call.renew())
    assert isinstance(answer, NoSuchCall) and call.notice()["ended"] is True


async def test_an_ended_call_keeps_the_rest_of_its_notice():
    call = await _call()
    call.someone_stays()
    await call.renew()
    before = dict(call.notice())
    await call.end()
    assert call.notice() == {**before, "meeting_id": 41, "ended": True}


async def test_the_end_is_written_although_the_lock_cannot_be_had(monkeypatch):
    monkeypatch.setattr(one_writer, "WAIT_SEC", 0.02)
    call = await _call()
    call.someone_stays()
    assert await call.calls.lock.try_lock(notice_lock_key(call.room))
    with pytest.raises(NoticeBusy):
        await call.renew()
    await call.end()
    assert call.notice()["ended"] is True


async def test_the_end_is_written_although_the_notice_cannot_be_read():
    class Unread(InMemoryCallRooms):
        async def read_metadata(self, room):
            raise RuntimeError("the room service does not answer")

    call = await _call(Unread())
    call.someone_stays()
    await call.end()
    assert call.notice()["ended"] is True and call.notice()["meeting_id"] == 41


async def test_a_writer_that_hangs_gives_the_notice_back(monkeypatch):
    monkeypatch.setattr(one_writer, "HOLD_SEC", 0.02)

    class Hanging(InMemoryCallRooms):
        async def update_metadata(self, room, metadata):
            await asyncio.sleep(60)

    call = await _call(Hanging())
    with pytest.raises(NoticeBusy):
        await call.renew()
    assert await call.calls.lock.try_lock(notice_lock_key(call.room))


async def test_a_write_that_lands_after_its_writer_gave_up_does_not_undo_the_end(monkeypatch):
    """The room service applies a renewal it got before the end, after the end."""
    call = await _call(InMemoryCallRooms())
    call.someone_stays()
    before = dict(call.notice())
    write, late = call.calls.rooms.update_metadata, [before]

    async def then_the_late_one(room, metadata):
        await write(room, metadata)
        if late:
            await write(room, late.pop())

    monkeypatch.setattr(call.calls.rooms, "update_metadata", then_the_late_one)
    await call.end()
    assert not late and call.notice() == {**before, "meeting_id": 41, "ended": True}


async def test_a_database_that_does_not_answer_holds_a_writer_no_longer_than_the_wait(monkeypatch):
    monkeypatch.setattr(one_writer, "WAIT_SEC", 0.02)

    class NoAnswer:
        async def try_lock(self, key):
            await asyncio.sleep(60)

    class NoAnswerAtTheEnd(InProcessLock):
        async def unlock(self, key):
            await asyncio.sleep(60)

    monkeypatch.setattr(one_writer, "GIVE_BACK_SEC", 0.02)
    call = await _call()
    call.someone_stays()
    call.calls.lock = NoAnswerAtTheEnd()
    async with asyncio.timeout(2):
        await call.renew()
    call.calls.lock = NoAnswer()
    async with asyncio.timeout(2):
        with pytest.raises(NoticeBusy):
            await call.renew()
        await call.end()
    assert call.notice()["ended"] is True


async def test_a_room_service_that_hangs_holds_the_end_no_longer_than_its_time(monkeypatch):
    monkeypatch.setattr(end, "END_SEC", 0.05)

    class Hanging(InMemoryCallRooms):
        async def update_metadata(self, room, metadata):
            await asyncio.sleep(60)

    call = await _call(Hanging())
    async with asyncio.timeout(2):
        await call.end()
    assert await call.calls.lock.try_lock(notice_lock_key(call.room))


async def test_few_writers_hold_a_connection_at_once_and_a_cancelled_one_gives_all_back():
    held, most = set(), []

    class Counting(InProcessLock):
        async def try_lock(self, key):
            held.add(key)
            most.append(len(held))
            await asyncio.sleep(0)
            return await super().try_lock(key)

        async def unlock(self, key):
            await asyncio.sleep(0)
            held.discard(key)
            await super().unlock(key)

    calls = Calls(CFG, InMemoryCallRooms(), Counting())

    async def write(n):
        async with one_writer.one_writer(calls, f"call-{n:012x}"):
            await asyncio.sleep(0.005)

    writers = [asyncio.ensure_future(write(n)) for n in range(20)]
    await asyncio.sleep(0.002)
    writers[0].cancel()
    await asyncio.gather(*writers, return_exceptions=True)
    await asyncio.sleep(0.01)
    assert max(most) == NOTICES_AT_ONCE and not held
    for n in range(NOTICES_AT_ONCE):
        await asyncio.wait_for(calls.turns.acquire(), 1)


async def test_a_call_whose_room_is_gone_is_not_named_and_no_room_comes_back():
    call = await _call()
    await call.calls.rooms.delete_room(call.room)
    assert await call.name() is False
    assert call.calls.rooms.rooms == {}


async def test_two_rooms_do_not_wait_for_each_other():
    calls = Calls(CFG, InMemoryCallRooms())
    async with one_writer.one_writer(calls, "call-000000000001"):
        async with one_writer.one_writer(calls, "call-000000000002"):
            pass


@pytest.mark.parametrize("setting", ["MEETING_API_TEST_DATABASE_URL", "MEETING_API_TEST_POOLER_URL"])
async def test_two_replicas_order_their_writers(setting):
    """Each replica has its own engine and lock object; only Postgres is between them, or Postgres behind a
    pooler in transaction mode, which may give each transaction another server connection."""
    if not os.getenv(setting):
        pytest.skip(f"needs a real database: set {setting} to run")
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from vexa_meeting_api.machinery.infra.single_flight import PgTransactionLock

    engines = [create_async_engine(os.environ[setting]) for _ in range(2)]
    try:
        locks = [PgTransactionLock(async_sessionmaker(e, expire_on_commit=False)) for e in engines]
        for _ in range(20):
            here = await _call()
            here.someone_stays()
            here.calls.lock = locks[0]
            there = _Started(Calls(CFG, here.calls.rooms, locks[1]), here.prepared)
            renewed, _ = await _together(here.renew(), there.end())
            # The end is written also when the lock cannot be had, so `ended` alone says nothing of the lock.
            assert not isinstance(renewed, one_writer.NoticeBusy), renewed
            assert here.notice()["ended"] is True

        # Taken and given back again and again while others use the pooler, no key stays held.
        async def turns(lock, n):
            for _ in range(25):
                while not await lock.try_lock(n % 3 + 1):
                    await asyncio.sleep(0.001)
                await asyncio.sleep(0)
                await lock.unlock(n % 3 + 1)

        ours = [PgTransactionLock(async_sessionmaker(engines[n % 2], expire_on_commit=False)) for n in range(6)]
        await asyncio.wait_for(asyncio.gather(*(turns(lock, n) for n, lock in enumerate(ours))), 30)
        for key in (1, 2, 3):
            assert await locks[0].try_lock(key) is True
            assert await locks[1].try_lock(key) is False
            await locks[0].unlock(key)
    finally:
        for e in engines:
            await e.dispose()
