"""The ``capabilities`` rows of /health, read without stopping the event loop.

``config_preflight.capability_health`` is synchronous, and when a cached verdict is past its
``ttl_s`` it probes the capability's endpoint: a metered STT round trip of up to ``timeout_s``
seconds. It runs here on a thread of its own, one read at a time, so any number of polls share one
probe. A poll waits ``WAIT_S`` for it and then answers with the rows read before; the next poll
carries the new verdict.
"""
from __future__ import annotations

import asyncio
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Optional

from . import config_preflight

#: How long a poll waits for a running probe. Under the chart's 5 s probe timeout.
WAIT_S = 1.0


class CapabilityRows:
    def __init__(self) -> None:
        self._thread: Optional[ThreadPoolExecutor] = None
        self._reading: Optional[Future] = None
        self._last: Optional[dict] = None

    async def read(self) -> dict:
        if self._thread is None:
            self._thread = ThreadPoolExecutor(max_workers=1, thread_name_prefix="capability-rows")
        if self._reading is None or self._reading.done():
            self._reading = self._thread.submit(config_preflight.capability_health)
        reading = self._reading
        # With no rows yet there is nothing else to answer with, so the first poll waits it out.
        await asyncio.wait({asyncio.wrap_future(reading)}, timeout=None if self._last is None else WAIT_S)
        if reading.done():
            self._last = reading.result()
        return self._last
