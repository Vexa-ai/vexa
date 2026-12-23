"""A signed JSON document read from a source while the service runs: new values without a deploy.

The format is ``signed-hot.v1``, described in this folder's README.md; tests/signed_hot.vectors.json holds every
implementation of it to the same answers. The document is an envelope ``{"payload": <JSON text>, "key_id",
"signature"}``. The Ed25519 signature is over
``<schema>\\n<payload>``, so a file signed as one schema is never accepted as another. The payload carries
``schema`` and an integer ``rev`` that only grows.

``SignedHotFile.current()`` reads at most every ``TTL_S`` (or the caller's ``ttl_s``), waits at most ``DEADLINE_S`` and never raises. A read that fails, or a document that
is unsigned, malformed, refused by the caller's ``validate``, OLDER than one already used, or another one under a
used revision, keeps the last good one, for as long as it takes; with none it answers None and the caller uses its built-in values.

This module knows no consumer: what the document means, its bounds and its switch belong to the caller.
"""
from __future__ import annotations

import asyncio
import base64
import contextvars
import hashlib
import json
import logging
import threading
import time
from typing import Awaitable, Callable, Optional

from vexa_meeting_api.machinery.infra.logs import log_event

log = logging.getLogger(__name__)

TTL_S = 30.0                    # the default; a caller may ask for less (ttl_s)
RETRY_S = 5.0                   # from the END of a failed read; the last good document serves meanwhile (retry_s)
DEADLINE_S = 3.0                # the whole read, the stored revision included: the longest a caller waits
STALE_S = 600.0                 # without a good read this long: said once, and once when it ends
MAX_HUNG = 4                    # reads past their deadline that may be left behind
MAX_BYTES = 2_000_000
MAX_REV = 2**53 - 1             # what a JavaScript reader holds exactly


class Refused(ValueError):
    """Why a document is not used, in words written here or by the caller's validator: safe to log. ``why`` is the
    kind of refusal, so that one kind in the log does not hide another."""

    def __init__(self, why: str, detail: str = "", document: Optional[tuple] = None):
        super().__init__(f"{why}: {detail}" if detail else why)
        self.why = why
        self.document = document          # (rev, sha256) of a signed document refused, or None when none was opened


def _json(text: str):
    def no_number(name: str):
        raise Refused("not JSON", name)       # NaN and the infinities, which Python would take

    return json.loads(text, parse_constant=no_number)


def trusted_keys(raw: Optional[str], *, name: str) -> dict:
    """A JSON list of {"id", "ed25519_public_pem"} as {id: public key}. ``name`` is the setting it came from. A
    list that cannot be read is logged and trusts nothing."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    from cryptography.hazmat.primitives.serialization import load_pem_public_key

    out: dict = {}
    try:
        for k in json.loads(raw) if raw and raw.strip() else []:
            key = load_pem_public_key(k["ed25519_public_pem"].encode())
            if not isinstance(key, Ed25519PublicKey):
                raise ValueError(f"{k['id']}: not an Ed25519 key")
            out[k["id"]] = key
    except Exception as e:  # noqa: BLE001 — a bad key list trusts nothing
        log.error("signed_hot: %s is not a key list (%s: %s); no document is accepted", name, type(e).__name__, e)
        return {}
    return out


def open_signed(raw: bytes, keys: dict, schema: str) -> dict:
    """The payload of an envelope whose signature one of ``keys`` made for ``schema``. Raises otherwise."""
    return _opened(raw, keys, schema)[1]


def _opened(raw: bytes, keys: dict, schema: str) -> tuple:
    """``open_signed`` with the SHA-256 of the signed bytes before it: (hex, document)."""
    if len(raw) > MAX_BYTES:
        raise Refused("too large", f"{len(raw)} bytes")
    envelope = _json(raw.decode("utf-8"))       # bytes would also be read as UTF-16, or with a BOM
    key = keys.get(envelope["key_id"])
    if key is None:
        raise Refused("not a trusted key", repr(envelope["key_id"]))
    payload = envelope["payload"]
    signed = f"{schema}\n{payload}".encode()
    key.verify(base64.b64decode(envelope["signature"], validate=True), signed)
    doc = _json(payload)
    if not isinstance(doc, dict) or doc.get("schema") != schema:
        raise Refused("another schema", f"not a {schema} document")
    if not isinstance(doc.get("rev"), int) or isinstance(doc["rev"], bool) or not 0 <= doc["rev"] <= MAX_REV:
        raise Refused("not a revision", repr(doc.get("rev")))
    return hashlib.sha256(signed).hexdigest(), doc


class SignedHotFile:
    """One signed document, kept fresh.

    ``validate`` is a plain function that raises on a document the caller cannot use and returns nothing; any
    answer, a coroutine included, refuses the document. It changes nothing: it runs at every read, also for a
    document that is then not used. ``last_used`` answers ``in_use`` of the newest
    document this deployment has used, ``(rev, sha256)``, or None, from storage that survives a restart. A sha256 of
    None is one nobody stored: that revision is accepted, and ``<event>_not_compared`` says so. Without ``last_used`` an older or another signed document put in the source is refused only
    until the process restarts. ``event`` names the log event of a refusal: each kind of
    failure once per run of failures, not per read, and each distinct signed document refused (by revision and sha256)
    once. ``ttl_s`` and ``retry_s`` set how often it reads, after a good and after a failed read. When a read fails and the last good one is ``stale_after_s`` old,
    ``<event>_stale`` is logged once, and ``<event>_fresh`` when it ends.

    Every caller gets the SAME document: read it, never change it."""

    def __init__(self, *, key: str, schema: str, keys: dict, reader: Callable[[str], Optional[bytes]],
                 event: str, span: str, validate: Optional[Callable[[dict], None]] = None,
                 last_used: Optional[Callable[[], Awaitable[Optional[tuple]]]] = None,
                 stale_after_s: float = STALE_S, ttl_s: float = TTL_S, retry_s: float = RETRY_S,
                 clock: Callable[[], float] = time.monotonic):
        self.key, self.schema, self.keys = key, schema, keys
        self._read, self._validate, self._last_used, self._clock = reader, validate, last_used, clock
        self._event, self._span = event, span
        self._ttl_s, self._retry_s = ttl_s, retry_s
        self._refresh: Optional[asyncio.Future] = None
        self._reads: list = []
        self._left: set = set()                   # reads given up that have not ended yet
        self._doc: Optional[dict] = None
        self._good_at: Optional[float] = None     # the last good read; before one, the first try
        self._stale_after, self._stale = stale_after_s, False
        self._next_read = float("-inf")
        self._said: set = set()                   # the kinds of failure, and the documents refused, logged in this run
        self._floor: Optional[tuple] = None       # (rev, sha256 or None) of the newest document used
        # (rev, sha256 of the signed bytes) of the document ``current()`` answers: what to store for ``last_used``
        self.in_use: Optional[tuple] = None

    def age_s(self) -> Optional[float]:
        """Seconds since the last good read: a valid document, the one in use again included, or no document where none
        was ever used. Before the first good read, since the first try; before that, None. It also grows while nobody
        calls ``current()``, with nothing wrong: alert on ``<event>_stale``, which is logged only when a read has just
        failed, and not on this number alone."""
        return None if self._good_at is None else self._clock() - self._good_at

    async def current(self) -> Optional[dict]:
        if self._clock() < self._next_read:
            return self._doc
        if self._refresh is None or self._refresh.done():
            self._refresh = asyncio.create_task(
                self._read_again(), context=contextvars.Context())      # not one caller's trace and user in the log
        # every caller waits for the same read, and a caller that goes away does not end it for the others
        await asyncio.shield(self._refresh)
        return self._doc

    async def _read_again(self) -> None:
        if self._good_at is None:
            self._good_at = self._clock()
        try:
            newest = await self._in_time()
            if newest is not None:
                self._use(*newest)
        except Exception as e:  # noqa: BLE001 — never the caller's failure
            self._next_read = self._clock() + self._retry_s
            self._say(e)
            if not self._stale and self.age_s() >= self._stale_after:
                self._stale = True
                self._log(f"{self._event}_stale", "error", {"age_s": round(self.age_s())})
            return
        age, self._good_at = self.age_s(), self._clock()
        if self._stale:
            self._stale = False
            self._log(f"{self._event}_fresh", "info", {"after_s": round(age)})
        self._said.clear()
        self._next_read = self._clock() + self._ttl_s

    def _use(self, sha256: str, doc: dict) -> None:
        rev, used = self._floor
        if doc["rev"] < rev:            # the stored one came, late, while this document was being read
            raise Refused("an older revision", f"{doc['rev']}, {rev} was already used", (doc["rev"], sha256))
        self._floor = self.in_use = (doc["rev"], sha256)        # no await up to the next line: a caller reads both
        self._doc = doc
        if doc["rev"] == rev and used is None:
            self._log(f"{self._event}_not_compared", "warning",
                      {"why": "this revision was used before and no sha256 of it was stored"})

    async def _in_time(self) -> Optional[tuple]:
        """``_newest`` within DEADLINE_S. ``wait_for`` would also wait for what it cancels to clean up, and a
        database session on a silent connection takes its time over that: here it is left to end by itself."""
        if len(self._left) >= MAX_HUNG:
            raise TimeoutError(f"{len(self._left)} earlier reads still hang")
        task = asyncio.create_task(self._newest())
        try:
            await asyncio.wait({task}, timeout=DEADLINE_S)
        finally:
            if not task.done():
                self._left.add(task)
                task.add_done_callback(self._ended)
                task.cancel()
        if not task.done():
            raise TimeoutError(f"no answer in {DEADLINE_S} s")
        if task.cancelled():
            raise Refused("cancelled", "the stored revision or the read gave up")
        return task.result()

    def _ended(self, task: asyncio.Task) -> None:
        self._left.discard(task)
        if not task.cancelled():
            task.exception()                      # looked at, so asyncio does not report it

    def _say(self, e: Exception) -> None:
        kind = e.why if isinstance(e, Refused) else type(e).__name__
        document = e.document if isinstance(e, Refused) else None
        # a signed document is said once each, so a second one refused for the same reason is not hidden by the first;
        # what has no signed document (a failed read, a bad signature) once per kind
        said = (kind, document) if document is not None else kind
        if said in self._said:
            return
        self._said.add(said)
        fields = {"error": f"Refused: {e}"[:300] if isinstance(e, Refused) else kind}
        if document is not None:
            fields.update(rev=document[0], sha256=document[1])
        # a library's own message may quote a credential or the document: only its kind is logged
        self._log(self._event, "error", fields)

    def _log(self, event: str, level: str, fields: dict) -> None:
        try:
            log_event(event, audience="ops", level=level, span=self._span,
                      fields={**fields, "keeping_rev": (self._doc or {}).get("rev")})
        except Exception:  # noqa: BLE001 — a log that cannot be written is not the caller's failure either
            pass

    async def _newest(self) -> Optional[tuple]:
        """(sha256, document), or None when there is no document and none was ever used."""
        if self._floor is None:
            rev, sha256 = (await self._last_used() if self._last_used is not None else None) or (-1, None)
            # a read that was left behind may come here late, after a newer one: the floor only rises
            if self._floor is None or rev > self._floor[0]:
                self._floor = (rev, sha256)
        raw = await self._bytes()
        if raw is None:
            if self._doc is not None or self._floor[0] >= 0:
                raise Refused("gone from the source", self.key)
            return None
        sha256, doc = _opened(raw, self.keys, self.schema)
        rev, used = self._floor
        this = (doc["rev"], sha256)
        if doc["rev"] < rev:
            raise Refused("an older revision", f"{doc['rev']}, {rev} was already used", this)
        if doc["rev"] == rev and used is not None and sha256 != used:
            raise Refused("another document under a used revision", f"{rev}, sha256 {sha256}, {used} was used", this)
        if self._validate is not None:
            try:
                answer = self._validate(doc)
            except Exception as e:  # noqa: BLE001 — whatever it raises, it refuses
                raise Refused("the validator refuses", f"revision {doc['rev']}: {type(e).__name__}: {e}", this) from e
            if answer is not None:
                if asyncio.iscoroutine(answer):
                    answer.close()
                raise Refused("the validator answered", f"{type(answer).__name__}; it must raise or return nothing", this)
        return sha256, doc

    async def _bytes(self) -> Optional[bytes]:
        """The read on a thread of its own. One that outlives the deadline can be neither ended nor waited for: it is
        left behind as a daemon, which holds up neither the process's other threads nor its exit, at most MAX_HUNG."""
        self._reads = [t for t in self._reads if t.is_alive()]
        if len(self._reads) >= MAX_HUNG:
            raise TimeoutError(f"{len(self._reads)} earlier reads still hang")
        loop = asyncio.get_running_loop()
        answer: asyncio.Future = loop.create_future()

        def settle(value, error) -> None:
            if not answer.done():
                answer.set_exception(error) if error is not None else answer.set_result(value)

        def read() -> None:
            value, error = None, None
            try:
                value = self._read(self.key)
            except Exception as e:  # noqa: BLE001 — raised again where it is awaited
                error = e
            try:
                loop.call_soon_threadsafe(settle, value, error)
            except RuntimeError:            # the loop closed meanwhile
                pass

        thread = threading.Thread(target=read, name=f"signed-hot-{self.key}", daemon=True)
        self._reads.append(thread)
        thread.start()
        return await answer


__all__ = ["DEADLINE_S", "MAX_BYTES", "MAX_REV", "RETRY_S", "Refused", "STALE_S", "SignedHotFile", "TTL_S", "open_signed",
           "trusted_keys"]
