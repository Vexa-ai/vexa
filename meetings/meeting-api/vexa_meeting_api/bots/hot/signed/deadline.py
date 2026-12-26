"""A read with a deadline that is not waited for past it. ``asyncio.wait_for`` also waits for what it
cancels to clean up, and a database session on a silent connection takes its time over that: here the
late read is left to end by itself, a bounded number of them."""
from __future__ import annotations

import asyncio
from typing import Any, Coroutine

from vexa_meeting_api.bots.hot.signed.errors import CANCELLED, Refused


class LeftBehind:
    def __init__(self, *, most: int, reads: str = "reads", gave_up: str = "the read gave up") -> None:
        """``reads`` and ``gave_up`` are the words its errors use for what is read."""
        self._most, self._reads, self._gave_up = most, reads, gave_up
        #: reads given up that have not ended yet
        self.left: set = set()

    async def within(self, read: Coroutine, seconds: float) -> Any:
        """The result of ``read`` within ``seconds``. Raises TimeoutError past it, and at once, without
        starting the read, while ``most`` earlier ones still hang; Refused when the read was cancelled
        from inside."""
        if len(self.left) >= self._most:
            read.close()
            raise TimeoutError(f"{len(self.left)} earlier {self._reads} still hang")
        task = asyncio.create_task(read)
        try:
            await asyncio.wait({task}, timeout=seconds)
        finally:
            if not task.done():
                self.left.add(task)
                task.add_done_callback(self._ended)
                task.cancel()
        if not task.done():
            raise TimeoutError(f"no answer in {seconds} s")
        if task.cancelled():
            raise Refused(CANCELLED, self._gave_up)
        return task.result()

    def _ended(self, task: asyncio.Task) -> None:
        self.left.discard(task)
        if not task.cancelled():
            task.exception()                      # looked at, so asyncio does not report it
