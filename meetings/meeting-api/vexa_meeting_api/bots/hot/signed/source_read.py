"""One blocking read of the source, on a thread of its own. A read that outlives its deadline can be
neither ended nor waited for: it is left behind as a daemon thread, at most MAX_HUNG of them, which holds
up neither the process's other threads nor its exit."""
from __future__ import annotations

import asyncio
import threading
from typing import Callable, Optional

MAX_HUNG = 4                    # reads past their deadline that may be left behind


class SourceRead:
    def __init__(self, reader: Callable[[str], Optional[bytes]], key: str) -> None:
        self._reader, self._key = reader, key
        self.threads: list = []

    async def bytes(self) -> Optional[bytes]:
        """The object's bytes, or None when the source has no such object. Raises what the reader raised,
        and TimeoutError while MAX_HUNG earlier reads still hang."""
        self.threads = [t for t in self.threads if t.is_alive()]
        if len(self.threads) >= MAX_HUNG:
            raise TimeoutError(f"{len(self.threads)} earlier reads still hang")
        loop = asyncio.get_running_loop()
        answer: asyncio.Future = loop.create_future()

        def settle(value, error) -> None:
            if not answer.done():
                answer.set_exception(error) if error is not None else answer.set_result(value)

        def read() -> None:
            value, error = None, None
            try:
                value = self._reader(self._key)
            except Exception as e:  # noqa: BLE001 — raised again where it is awaited
                error = e
            try:
                loop.call_soon_threadsafe(settle, value, error)
            except RuntimeError:            # the loop closed meanwhile
                pass

        thread = threading.Thread(target=read, name=f"signed-hot-{self._key}", daemon=True)
        self.threads.append(thread)
        thread.start()
        return await answer
