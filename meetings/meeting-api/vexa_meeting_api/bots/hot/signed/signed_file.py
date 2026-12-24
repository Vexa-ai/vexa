"""SignedHotFile: one signed document, kept fresh. A read that fails, or a document that is refused,
keeps the last good one for as long as it takes; with none the caller uses its built-in values."""
from __future__ import annotations

import asyncio
import contextvars
import time
from typing import Awaitable, Callable, Optional

from vexa_meeting_api.bots.hot.signed import errors
from vexa_meeting_api.bots.hot.signed.deadline import LeftBehind
from vexa_meeting_api.bots.hot.signed.envelope import opened
from vexa_meeting_api.bots.hot.signed.errors import Refused
from vexa_meeting_api.bots.hot.signed.refusal_log import RefusalLog
from vexa_meeting_api.bots.hot.signed.revision_floor import RevisionFloor
from vexa_meeting_api.bots.hot.signed.source_read import MAX_HUNG, SourceRead

TTL_S = 30.0                    # between reads; a caller may ask for less
RETRY_S = 5.0                   # from the end of a failed read; the last good document serves meanwhile
DEADLINE_S = 3.0                # the whole read, the stored revision included: the longest a caller waits
STALE_S = 600.0                 # without a good read this long: said once, and once when it ends


class SignedHotFile:
    """``validate`` raises on a document the caller cannot use and returns nothing; any answer refuses the
    document. It runs at every read, so it changes nothing. ``last_used`` answers ``in_use`` of the
    newest document this deployment has used, from storage that survives a restart; without it an older
    document is refused only until the process restarts.

    Every caller gets the same document: read it, never change it."""

    def __init__(self, *, key: str, schema: str, keys: dict, reader: Callable[[str], Optional[bytes]],
                 event: str, span: str, validate: Optional[Callable[[dict], None]] = None,
                 last_used: Optional[Callable[[], Awaitable[Optional[tuple]]]] = None,
                 stale_after_s: float = STALE_S, ttl_s: float = TTL_S, retry_s: float = RETRY_S,
                 clock: Callable[[], float] = time.monotonic):
        self.key, self.schema, self.keys = key, schema, keys
        self._validate, self._clock = validate, clock
        self._ttl_s, self._retry_s, self._stale_after = ttl_s, retry_s, stale_after_s
        self._source = SourceRead(reader, key)
        self._floor = RevisionFloor(last_used)
        self._deadline = LeftBehind(most=MAX_HUNG, gave_up="the stored revision or the read gave up")
        self._log = RefusalLog(event, span, keeping_rev=lambda: (self._doc or {}).get("rev"))
        self._doc: Optional[dict] = None
        self._refresh: Optional[asyncio.Future] = None
        self._good_at: Optional[float] = None     # the last good read; before one, the first try
        self._stale = False
        self._next_read = float("-inf")
        # (rev, sha256 of the signed bytes) of the document ``current()`` answers: what to store for ``last_used``.
        # Read it right after ``await current()``, with nothing awaited in between.
        self.in_use: Optional[tuple] = None

    async def current(self) -> Optional[dict]:
        """The document, or None. Never raises. Every caller waits for the same read, at most DEADLINE_S,
        and a caller that goes away does not end it for the others."""
        if self._clock() < self._next_read:
            return self._doc
        if self._refresh is None or self._refresh.done():
            self._refresh = asyncio.create_task(
                self._read_again(), context=contextvars.Context())      # not one caller's trace and user in the log
        await asyncio.shield(self._refresh)
        return self._doc

    def age_s(self) -> Optional[float]:
        """Seconds since the last good read; before the first, since the first try; before that, None.
        It also grows while nobody calls ``current()``: alert on ``<event>_stale``, not on this alone."""
        return None if self._good_at is None else self._clock() - self._good_at

    async def _read_again(self) -> None:
        """One read, and when to read next: TTL after a good one, RETRY after a failed one."""
        if self._good_at is None:
            self._good_at = self._clock()
        try:
            newest = await self._deadline.within(self._newest(), DEADLINE_S)
            if newest is not None:
                self._use(*newest)
        except Exception as e:  # noqa: BLE001 — never the caller's failure
            self._next_read = self._clock() + self._retry_s
            self._log.failed(e)
            self._say_if_stale()
            return
        self._say_if_fresh_again()
        self._good_at = self._clock()
        self._log.good_read()
        self._next_read = self._clock() + self._ttl_s

    async def _newest(self) -> Optional[tuple]:
        """(sha256, document) of what the source holds, checked; None when there is no document and none
        was ever used."""
        await self._floor.load()
        raw = await self._source.bytes()
        if raw is None:
            if self._doc is not None or self._floor.any_used:
                raise Refused(errors.GONE, self.key)
            return None
        sha256, doc = opened(raw, self.keys, self.schema)
        self._floor.admit(doc["rev"], sha256)
        self._ask_validator(doc, sha256)
        return sha256, doc

    def _use(self, sha256: str, doc: dict) -> None:
        """Puts the document in use. The floor is asked again: the stored revision may have come late,
        while this document was being read. No await between setting ``in_use`` and the document."""
        rev = doc["rev"]
        not_compared = self._floor.raise_to(rev, sha256)
        self.in_use = (rev, sha256)
        self._doc = doc
        if not_compared:
            self._log.not_compared()

    def _ask_validator(self, doc: dict, sha256: str) -> None:
        """Raises Refused when the caller's validator raises, or answers anything at all."""
        if self._validate is None:
            return
        this = (doc["rev"], sha256)
        try:
            answer = self._validate(doc)
        except Exception as e:  # noqa: BLE001 — whatever it raises, it refuses
            raise Refused(errors.VALIDATOR_REFUSES, f"revision {doc['rev']}: {type(e).__name__}: {e}", this) from e
        if answer is not None:
            if asyncio.iscoroutine(answer):
                answer.close()
            raise Refused(errors.VALIDATOR_ANSWERED,
                          f"{type(answer).__name__}; it must raise or return nothing", this)

    def _say_if_stale(self) -> None:
        if not self._stale and self.age_s() >= self._stale_after:
            self._stale = True
            self._log.stale(self.age_s())

    def _say_if_fresh_again(self) -> None:
        if self._stale:
            self._stale = False
            self._log.fresh(self.age_s())
