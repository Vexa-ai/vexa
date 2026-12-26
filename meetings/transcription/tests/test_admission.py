"""Which request gets a slot, which waits and which is refused."""
from __future__ import annotations

import asyncio

import pytest
from fastapi import HTTPException

from vexa_transcription.settings import LoadSettings
from vexa_transcription.slots import Slots, read_tier

BUSY = "Service busy. Please retry later."
NO_DEFERRED = "Deferred tier is out of capacity. Please retry later."
OVERLOADED = "Service temporarily overloaded. Please retry later."


class Held:
    """Requests that hold or wait for a slot until told to finish."""

    def __init__(self, slots: Slots) -> None:
        self.slots = slots
        self.finish = asyncio.Event()
        self.tasks: list[asyncio.Task] = []

    async def add(self, tier: str = "realtime") -> asyncio.Task:
        async def hold():
            async with self.slots.take(tier):
                await self.finish.wait()
        self.tasks.append(asyncio.create_task(hold()))
        await asyncio.sleep(0)
        return self.tasks[-1]

    async def end(self) -> None:
        self.finish.set()
        await asyncio.gather(*self.tasks, return_exceptions=True)


async def _refusal(slots: Slots, tier: str) -> HTTPException:
    with pytest.raises(HTTPException) as refused:
        async with slots.take(tier):
            pass
    assert refused.value.status_code == 503
    return refused.value


async def test_a_full_service_refuses_at_once_by_default():
    slots = Slots(LoadSettings(max_active=1, retry_after_s=0))
    held = Held(slots)
    await held.add()
    refused = await _refusal(slots, "realtime")
    assert refused.detail == BUSY
    assert refused.headers == {"Retry-After": "1"}
    await held.end()
    async with slots.take("realtime"):
        assert slots.active == {"realtime": 1, "deferred": 0}


async def test_without_fail_fast_requests_wait_up_to_the_limit():
    slots = Slots(LoadSettings(max_active=1, max_waiting=1, fail_fast=False))
    held = Held(slots)
    await held.add()
    await held.add()
    assert slots.waiting == 1
    assert (await _refusal(slots, "realtime")).detail == OVERLOADED
    await held.end()
    assert slots.waiting == 0 and slots.active == {"realtime": 0, "deferred": 0}


async def test_a_deferred_request_leaves_the_reserved_slot_to_live_meetings():
    slots = Slots(LoadSettings(max_active=2, realtime_reserved=1))
    held = Held(slots)
    await held.add("deferred")
    assert (await _refusal(slots, "deferred")).detail == NO_DEFERRED
    await held.add("realtime")
    assert slots.active == {"realtime": 1, "deferred": 1}
    await held.end()


async def test_deferred_requests_that_waited_never_take_the_reserved_slot():
    """Two deferred requests come in while a slot is being handed to a waiting live request, so the service
    looks one slot short of full and both pass the first checks. The tier has room for one: the first waits
    for its slot, the second is refused at once rather than after a wait, and the reserved slot stays free."""
    slots = Slots(LoadSettings(max_active=2, realtime_reserved=1, fail_fast=False))
    first_ends, rest_end, deferred_end = asyncio.Event(), asyncio.Event(), asyncio.Event()
    peak = {"deferred": 0}

    async def live(ends: asyncio.Event):
        async with slots.take("realtime"):
            await ends.wait()

    async def deferred():
        await first_ends.wait()
        async with slots.take("deferred"):
            peak["deferred"] = max(peak["deferred"], slots.active["deferred"])
            await deferred_end.wait()

    tasks = [asyncio.create_task(live(first_ends)), asyncio.create_task(live(rest_end))]
    await asyncio.sleep(0)
    tasks.append(asyncio.create_task(live(rest_end)))
    await asyncio.sleep(0)
    assert slots.waiting == 1
    later = [asyncio.create_task(deferred()), asyncio.create_task(deferred())]
    await asyncio.sleep(0)
    first_ends.set()
    for _ in range(5):
        await asyncio.sleep(0)
    # The case itself: the freed slot went to the live request that waited, and the first deferred one waits.
    assert slots.active == {"realtime": 2, "deferred": 0} and slots.waiting == 1
    assert later[1].done(), "the second deferred request waits for a slot it may not use"
    refused = later[1].exception()
    assert isinstance(refused, HTTPException) and refused.detail == NO_DEFERRED
    assert refused.headers == {"Retry-After": "1"}
    rest_end.set()
    for _ in range(10):
        await asyncio.sleep(0)
    assert peak["deferred"] == 1, "two deferred requests ran in a service that keeps one slot for live meetings"
    deferred_end.set()
    await later[0]
    await asyncio.gather(*tasks)
    assert slots.active == {"realtime": 0, "deferred": 0} and slots.waiting == 0
    async with slots.take("realtime"), slots.take("realtime"):
        pass


async def test_a_caller_that_gives_up_while_waiting_leaves_nothing_behind():
    slots = Slots(LoadSettings(max_active=1, fail_fast=False))
    held = Held(slots)
    await held.add()
    waiting = await held.add()
    waiting.cancel()
    await asyncio.gather(waiting, return_exceptions=True)
    assert slots.waiting == 0
    await held.end()
    async with slots.take("realtime"):
        pass


@pytest.mark.parametrize("said,tier", [("deferred", "deferred"), (" Deferred ", "deferred"), (None, "realtime"),
                                       ("", "realtime"), ("urgent", "realtime")])
def test_an_unknown_tier_is_realtime(said, tier):
    assert read_tier(said) == tier
