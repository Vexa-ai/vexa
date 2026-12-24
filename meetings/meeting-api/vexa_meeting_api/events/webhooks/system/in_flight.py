"""System sends still on their way, so a shutdown can wait for them instead of dropping them."""
from __future__ import annotations

import asyncio

_IN_FLIGHT: set = set()


def track_send(task: "asyncio.Future") -> "asyncio.Future":
    """Hold a send started as its own task until it ends; returns the task."""
    _IN_FLIGHT.add(task)
    task.add_done_callback(_IN_FLIGHT.discard)
    return task


async def drain_system_sends(timeout: float = 5.0) -> int:
    """Wait up to `timeout` seconds for the sends in flight; returns how many were still running."""
    pending = [t for t in _IN_FLIGHT if not t.done()]
    if not pending:
        return 0
    _done, still = await asyncio.wait(pending, timeout=timeout)
    return len(still)
