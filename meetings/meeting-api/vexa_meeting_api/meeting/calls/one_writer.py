"""One writer at a time for a room's notice, across replicas.

The start of a call names its meeting in the notice, its owner renews the link in it, and its end marks it
ended. The room service only writes a notice whole and has no "only if unchanged", so each of the three reads
the notice and writes it back under the room's lock, changing nothing but its own field.
"""
from __future__ import annotations

import asyncio
import binascii
import time
from contextlib import asynccontextmanager
from typing import AsyncIterator

from vexa_meeting_api.machinery.infra.single_flight import AdvisoryLock
from vexa_meeting_api.meeting.calls.deployment import Calls
from vexa_meeting_api.meeting.calls.errors import CallServerFailed

#: "CAL\0", the high 32 bits of every room's lock key: apart from the loops' keys and the small per-user ones.
NOTICE_LOCK_CLASSID = 0x43414C00
#: How long a writer may hold the lock, and how long the next one waits for it. The wait is the longer, so a
#: writer whose room service hangs is over before the next one gives up.
HOLD_SEC = 5.0
WAIT_SEC = 6.0
PAUSE_SEC = 0.1


class NoticeBusy(CallServerFailed):
    """The room's notice could not be changed in time: another writer, the lock or the room service held it up."""


def notice_lock_key(room: str) -> int:
    return (NOTICE_LOCK_CLASSID << 32) | binascii.crc32(room.encode("utf-8"))


@asynccontextmanager
async def one_writer(calls: Calls, room: str) -> AsyncIterator[None]:
    """Hold the room's notice for the body. `NoticeBusy` when it cannot be had, or when the body takes too long."""
    key = notice_lock_key(room)
    await _take(calls.lock, key)
    try:
        async with asyncio.timeout(HOLD_SEC):
            yield
    except TimeoutError as e:
        raise NoticeBusy("the call's notice was not changed in time") from e
    finally:
        await calls.lock.unlock(key)


async def _take(lock: AdvisoryLock, key: int) -> None:
    until = time.monotonic() + WAIT_SEC
    while True:
        try:
            if await lock.try_lock(key):
                return
        except Exception as e:  # noqa: BLE001 — the database behind the lock did not answer
            raise NoticeBusy("the lock on the call's notice could not be asked for") from e
        if time.monotonic() >= until:
            raise NoticeBusy("the call's notice is being changed by somebody else")
        await asyncio.sleep(PAUSE_SEC)
