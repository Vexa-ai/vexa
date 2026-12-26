"""lifecycle.v1 egress adapter — HTTP callback to meeting-api.

Mirrors ``meetings/bot/src/adapters/lifecycle-http.ts``: POSTs each lifecycle.v1 event verbatim to
``meetingApiCallbackUrl`` (headers: ``content-type: application/json`` + optional
``authorization: Bearer <MeetingToken>``). ``emit`` never raises.

A report from inside the meeting waits in a queue and is tried, in order and beside the bot's work, until
meeting-api takes it or refuses it, or the end is reported. The end is tried a bounded number of times, and
``emit`` waits for it: the process exits after it. Each try sends what still waits first, because meeting-api
takes ``completed`` only from a bot it knows to be in the meeting.

Injected with a minimal async ``post(url, headers, body) -> (ok, status)`` callable so this is
offline-testable with a fake — no live meeting-api required.
"""

from __future__ import annotations

import asyncio
import json
from typing import Awaitable, Callable, Optional

#: (url, headers, json-body-str) -> (ok, status). The real adapter wraps httpx.AsyncClient.post.
PostFn = Callable[[str, dict[str, str], str], Awaitable[tuple[bool, int]]]

#: What one POST came to: the status answered, or None without an answer; the error, or None when it is done.
Tried = tuple[Optional[int], Optional[str]]

ENDS = ("completed", "failed")

#: The answers with which meeting-api refuses the report itself: the meeting is past that status, or the body
#: breaks the contract. The same report gets the same answer again.
REFUSED = (409, 422)


class LifecycleSink:
    def __init__(
        self,
        callback_url: str,
        *,
        token: Optional[str] = None,
        post: PostFn,
        retries: int = 5,
        backoff_s: float = 0.5,
        max_pause_s: float = 10.0,
        sleep: Optional[Callable[[float], Awaitable[None]]] = None,
        log: Optional[Callable[[str], None]] = None,
    ):
        self._url = callback_url
        self._headers = {"content-type": "application/json"}
        if token:  # the session's MeetingToken, the bot's only credential
            self._headers["authorization"] = f"Bearer {token}"
        self._post = post
        self._retries = max(1, retries)
        self._backoff_s = backoff_s
        self._max_pause_s = max_pause_s
        self._sleep = sleep or asyncio.sleep
        self._log = log or (lambda m: print(m, flush=True))
        self._waiting: list[dict] = []      # not taken by meeting-api yet, oldest first
        self._delivery: Optional[asyncio.Task[None]] = None
        self._ending = asyncio.Event()

    async def emit(self, event: dict) -> None:
        if not self._url:
            self._log(f"[discord-bot] lifecycle.v1 {event.get('status')} not reported: no meetingApiCallbackUrl")
        elif event.get("status") in ENDS:
            await self._emit_end(event)
        elif not self._ending.is_set():
            self._waiting.append(event)
            if self._delivery is None or self._delivery.done():
                self._delivery = asyncio.create_task(self._deliver_waiting())

    async def _deliver_waiting(self) -> None:
        """Send what waits, oldest first, until none is left or the end takes over."""
        pause = self._backoff_s
        while self._waiting and not self._ending.is_set():
            _, error = await self._send_oldest()
            if error is None:
                pause = self._backoff_s
                continue
            self._log(f"[discord-bot] lifecycle.v1 {self._waiting[0].get('status')} POST failed: {error} "
                      f"(again in {pause:g} s)")
            await self._pause(pause)
            pause = min(pause * 2, self._max_pause_s)

    async def _pause(self, seconds: float) -> None:
        """Wait, but no longer than until the end is reported."""
        waits = [asyncio.ensure_future(self._sleep(seconds)), asyncio.ensure_future(self._ending.wait())]
        try:
            await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for wait in waits:
                wait.cancel()

    async def _send_oldest(self) -> Tried:
        """Post the oldest waiting report, and drop it when it is taken or refused."""
        event = self._waiting[0]
        status, error = await self._try(event)
        if status in REFUSED:
            self._log(f"[discord-bot] lifecycle.v1 {event.get('status')} refused: {error}")
            error = None
        if error is None:
            self._waiting.pop(0)
        return status, error

    async def _try(self, event: dict) -> Tried:
        try:
            ok, status = await self._post(self._url, self._headers, json.dumps(event))
        except Exception as e:  # noqa: BLE001 — a network error never leaves emit
            return None, str(e) or type(e).__name__
        return status, None if ok else f"HTTP {status}"

    async def _emit_end(self, event: dict) -> None:
        self._ending.set()
        if self._delivery is not None:
            await self._delivery    # a POST on its way is waited for, so that it cannot arrive after the end
        error: Optional[str] = None
        for attempt in range(1, self._retries + 1):
            status, error = None, None
            while self._waiting and error is None:
                status, error = await self._send_oldest()
            # A meeting-api that answers, but fails on an older report, may still take the end.
            if error is None or status is not None or attempt == self._retries:
                _, error = await self._try(event)
                if error is None:
                    return
            if attempt < self._retries:
                await self._sleep(self._backoff_s * (2 ** (attempt - 1)))
        self._log(
            f"[discord-bot] lifecycle.v1 {event.get('status')} POST failed after "
            f"{self._retries} attempt(s): {error} (giving up)"
        )
