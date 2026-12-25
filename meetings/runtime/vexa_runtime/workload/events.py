"""Delivery of RuntimeEvents to a workload's `callbackUrl`. An event is kept until the receiver answers
2xx or 3xx, for at most `KEEP_SEC`, so a receiver that is down for a while still hears everything.
"""
from __future__ import annotations

import itertools
import json
import logging
import queue
import threading
import zlib
from typing import Callable, Optional, Protocol
from uuid import uuid4

from vexa_runtime.workload.clock import Clock, SystemClock

logger = logging.getLogger("vexa_runtime.events")

Poster = Callable[[str, dict, dict], int]   # (url, json body, headers) → HTTP status
Signer = Callable[[str, dict], dict]        # (url, event) → the headers of one attempt

KEEP_SEC = 3600   # an event not accepted by then is dropped, with the log line `runtime_event_dropped`
SENDERS = 4       # sender threads; each workload's events always go through the same one


class PendingStore(Protocol):
    """Where undelivered events wait."""

    def put(self, key: str, value: dict) -> None: ...
    def get_all(self) -> dict[str, dict]: ...
    def delete(self, key: str) -> None: ...


class InMemoryPendingStore:
    def __init__(self) -> None:
        self._d: dict[str, dict] = {}

    def put(self, key: str, value: dict) -> None:
        self._d[key] = value

    def get_all(self) -> dict[str, dict]:
        return dict(self._d)

    def delete(self, key: str) -> None:
        self._d.pop(key, None)


class RedisPendingStore:
    """Pending deliveries under `runtime:callback:*`, each with a time to live. A record that cannot be read is
    skipped and stays until it expires, so that it can be looked at; the log names its key once."""

    PREFIX = "runtime:callback:"

    def __init__(self, redis, ttl: int = KEEP_SEC) -> None:
        self._r = redis
        self._ttl = ttl
        self._malformed: set[str] = set()   # keys the log has named

    def put(self, key: str, value: dict) -> None:
        self._r.set(f"{self.PREFIX}{key}", json.dumps(value), ex=self._ttl)

    def get_all(self) -> dict[str, dict]:
        out: dict[str, dict] = {}
        malformed: set[str] = set()
        for raw_key in self._r.scan_iter(match=f"{self.PREFIX}*"):
            key = _text(raw_key)[len(self.PREFIX):]
            if ":" in key:   # not a delivery: a receiver keeps the signatures it has seen under `…seen:`
                continue
            try:
                raw = self._r.get(f"{self.PREFIX}{key}")
                if raw is not None:
                    out[key] = _record(_text(raw))
            except Exception as e:  # noqa: BLE001 — only what the record itself causes is caught
                if not _is_the_records_fault(e):
                    raise
                malformed.add(key)
                self._skip(key)
        self._malformed = malformed   # one that is gone is forgotten
        return out

    def _skip(self, key: str) -> None:
        name = f"{self.PREFIX}{key}"
        if key not in self._malformed:
            logger.error("runtime_event_malformed key=%r: it is not sent, and expires within %d s", name, self._ttl)
        if self._r.ttl(name) == -1:   # no time to live: it would stay for ever
            self._r.expire(name, self._ttl)

    def delete(self, key: str) -> None:
        self._r.delete(f"{self.PREFIX}{key}")


class CallbackQueue:
    """`enqueue` records a delivery and tries it once; `post` records it and leaves the first try to a
    sender thread, so that the caller never waits for the receiver; `sweep` retries everything still
    pending. Each workload's events go through one of `SENDERS` threads, always the same, so a slow answer
    about one workload holds up only the workloads that share its thread.

    The events of one workload arrive in the order they were made: while one of them waits for a retry,
    none after it is sent. Every attempt is signed when it is made: a receiver refuses a signature that is
    old or already seen, so an event is stored without one. The same event can arrive twice, when an answer
    is lost. A store that does not answer costs the event its retries, never the workload its start or its
    stop."""

    def __init__(
        self,
        poster: Optional[Poster] = None,
        store: Optional[PendingStore] = None,
        max_attempts: int = 0,
        sign: Optional[Signer] = None,
        clock: Optional[Clock] = None,
    ) -> None:
        self.poster = poster or http_poster
        self.store = store or InMemoryPendingStore()
        self.max_attempts = max_attempts   # 0: as often as KEEP_SEC allows
        self.sign = sign
        self.clock: Clock = clock or SystemClock()
        self._sending: set[str] = set()    # an event being sent now is not sent by a sweep beside it
        self._held: set[str] = set()       # workloads with an event that waits for a retry
        self._lock = threading.Lock()
        self._order = itertools.count()
        self._outboxes: list["queue.Queue[tuple[str, dict]]"] = [queue.Queue() for _ in range(SENDERS)]
        self._senders: list[Optional[threading.Thread]] = [None] * SENDERS

    def enqueue(self, url: str, event: dict) -> str:
        key, record = self._new(url, event)
        self._send(key, record)
        return key

    def post(self, url: str, event: dict) -> str:
        """Keep the delivery now and send it from its workload's sender thread, in the order of `post`."""
        key = uuid4().hex
        n = zlib.crc32(str(event.get("workloadId")).encode()) % SENDERS
        with self._lock:
            self._sending.add(key)        # the sender's: a sweep leaves it alone until it was tried
            sender = self._senders[n]
            if sender is None or not sender.is_alive():
                sender = threading.Thread(target=self._send_posted, args=(self._outboxes[n],),
                                          name=f"runtime-events-{n}", daemon=True)
                self._senders[n] = sender
                sender.start()
        key, record = self._new(url, event, key)
        self._outboxes[n].put((key, record))
        return key

    def wait_sent(self, timeout: float = 10.0) -> bool:
        """Wait until every posted event has had its first try; False when the time ran out."""
        with self._lock:
            started = [n for n, sender in enumerate(self._senders) if sender is not None]
        marks = []
        for n in started:
            done = threading.Event()
            self._outboxes[n].put(("", {"done": done}))
            marks.append(done)
        return all(done.wait(timeout) for done in marks)

    def _new(self, url: str, event: dict, key: Optional[str] = None) -> tuple[str, dict]:
        # A key no other process makes: a store may outlive this one, or serve two at once.
        key = key or uuid4().hex
        record = {"url": url, "event": event, "attempts": 0, "queued_at": self.clock.now(), "seq": next(self._order)}
        self._keep(key, record)
        return key, record

    def _send_posted(self, outbox: "queue.Queue[tuple[str, dict]]") -> None:
        while True:
            key, record = outbox.get()
            if not key:
                record["done"].set()
                continue
            try:
                self._send(key, record, taken=True)
            except Exception as e:  # noqa: BLE001 — the sender outlives any one event
                logger.warning("callback %s could not be tried: %s", key, e)
                self._sent(key)

    def _send(self, key: str, record: dict, taken: bool = False) -> None:
        """Try the delivery once, unless an earlier event of its workload waits for a retry."""
        workload = record["event"].get("workloadId")
        with self._lock:
            if not taken:
                self._sending.add(key)
            held = workload in self._held
        pending = False
        try:
            pending = not held and not self._attempt(key, record)
        finally:
            # One step: a sweep that rebuilds the held set sees either the event still being sent or its
            # workload held, never neither.
            with self._lock:
                if pending:
                    self._held.add(workload)
                self._sending.discard(key)

    def sweep(self) -> int:
        """Retry every still-pending delivery once, the oldest first; a workload's events after one that
        is still pending wait for the next sweep. Returns how many remain pending afterward."""
        pending = self.store.get_all()
        waiting: set = set()
        for key in sorted(pending, key=lambda k: (pending[k].get("queued_at", 0), pending[k].get("seq", 0))):
            workload = pending[key]["event"].get("workloadId")
            with self._lock:
                if key in self._sending:
                    waiting.add(workload)
                    continue
                if workload in waiting:
                    continue
                self._sending.add(key)
            try:
                if not self._attempt(key, pending[key]):
                    waiting.add(workload)
            finally:
                self._sent(key)
        left = self.store.get_all()
        with self._lock:
            # A workload waits while one of its events has been tried and is still pending; one that is
            # with the sender has not been tried yet.
            self._held = {record["event"].get("workloadId") for key, record in left.items()
                          if record.get("attempts", 0) > 0 and key not in self._sending}
        return len(left)

    def pending_count(self) -> int:
        return len(self.store.get_all())

    def _keep(self, key: str, record: dict) -> None:
        try:
            self.store.put(key, record)
        except Exception as e:  # noqa: BLE001 — whatever stops the store, the event is still sent
            logger.warning("callback %s could not be kept for a retry: %s", key, e)

    def _drop(self, key: str) -> None:
        try:
            self.store.delete(key)
        except Exception as e:  # noqa: BLE001 — it is sent again until the store answers
            logger.warning("callback %s could not be removed: %s", key, e)

    def _sent(self, key: str) -> None:
        with self._lock:
            self._sending.discard(key)

    def _attempt(self, key: str, record: dict) -> bool:
        """One try; False when the event is still pending after it."""
        record["attempts"] = record.get("attempts", 0) + 1
        try:
            headers = self.sign(record["url"], record["event"]) if self.sign else {}
            code = self.poster(record["url"], record["event"], headers)
            if code < 400:
                self._drop(key)
                logger.info("callback %s delivered (attempt %d) -> %s", key, record["attempts"], code)
                return True
            logger.warning("callback %s got %d (attempt %d)", key, code, record["attempts"])
        except Exception as e:  # noqa: BLE001 — whatever stopped the delivery, it is tried again
            logger.warning("callback %s delivery failed (attempt %d): %s", key, record["attempts"], e)

        now = self.clock.now()
        record["queued_at"] = min(record.get("queued_at", now), now)   # one from the future would never be old
        age = now - record["queued_at"]
        if age >= KEEP_SEC or (self.max_attempts and record["attempts"] >= self.max_attempts):
            event = record["event"]
            logger.error("runtime_event_dropped workload=%s state=%s attempts=%d age_sec=%d",
                         event.get("workloadId"), event.get("state"), record["attempts"], age)
            self._drop(key)
            return True
        self._keep(key, record)
        return False


def http_poster(url: str, payload: dict, headers: dict) -> int:
    """POST the event with httpx and return the status."""
    import httpx

    return httpx.post(url, json=payload, headers=headers, timeout=10.0).status_code


def _record(raw: str) -> dict:
    """A pending delivery as it was kept, or ValueError when it is none."""
    record = json.loads(raw)
    if not (isinstance(record, dict) and isinstance(record.get("url"), str) and record["url"]
            and isinstance(record.get("event"), dict) and type(record.get("attempts", 0)) is int
            and type(record.get("queued_at", 0)) in (int, float) and 0 <= record.get("queued_at", 0) < float("inf")):
        raise ValueError("not a pending delivery")
    return record


def _is_the_records_fault(error: Exception) -> bool:
    """Not text, not JSON, nested too deep, no delivery, or a Redis key of another type. A Redis that does not
    answer is none of these."""
    return isinstance(error, (ValueError, RecursionError)) or str(error).startswith("WRONGTYPE")


def _text(value) -> str:
    return value.decode() if isinstance(value, (bytes, bytearray)) else value
