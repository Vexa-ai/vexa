"""Delivery of RuntimeEvents to a workload's `callbackUrl`. An event is kept until the receiver answers
2xx or 3xx, for at most `KEEP_SEC`, so a receiver that is down for a while still hears everything.
"""
from __future__ import annotations

import json
import logging
import threading
from typing import Callable, Optional, Protocol
from uuid import uuid4

from vexa_runtime.workload.clock import Clock, SystemClock

logger = logging.getLogger("vexa_runtime.events")

Poster = Callable[[str, dict, dict], int]   # (url, json body, headers) → HTTP status
Signer = Callable[[str, dict], dict]        # (url, event) → the headers of one attempt

KEEP_SEC = 3600   # an event not accepted by then is dropped, with the log line `runtime_event_dropped`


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
    """Pending deliveries under `runtime:callback:*`, each with a time to live."""

    PREFIX = "runtime:callback:"

    def __init__(self, redis, ttl: int = KEEP_SEC) -> None:
        self._r = redis
        self._ttl = ttl

    def put(self, key: str, value: dict) -> None:
        self._r.set(f"{self.PREFIX}{key}", json.dumps(value), ex=self._ttl)

    def get_all(self) -> dict[str, dict]:
        out: dict[str, dict] = {}
        for raw_key in self._r.scan_iter(match=f"{self.PREFIX}*"):
            key = _text(raw_key)[len(self.PREFIX):]
            if ":" in key:   # not a delivery: a receiver keeps the signatures it has seen under `…seen:`
                continue
            raw = self._r.get(f"{self.PREFIX}{key}")
            if raw is not None:
                out[key] = json.loads(_text(raw))
        return out

    def delete(self, key: str) -> None:
        self._r.delete(f"{self.PREFIX}{key}")


class CallbackQueue:
    """`enqueue` records a delivery and tries it once; `sweep` retries everything still pending.

    Every attempt is signed when it is made: a receiver refuses a signature that is old or already seen,
    so an event is stored without one. The same event can arrive twice, when an answer is lost. A store
    that does not answer costs the event its retries, never the workload its start or its stop."""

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
        self._lock = threading.Lock()

    def enqueue(self, url: str, event: dict) -> str:
        # A key no other process makes: a store may outlive this one, or serve two at once.
        key = uuid4().hex
        record = {"url": url, "event": event, "attempts": 0, "queued_at": self.clock.now()}
        with self._lock:
            self._sending.add(key)
        try:
            self._keep(key, record)
            self._attempt(key, record)
        finally:
            self._sent(key)
        return key

    def sweep(self) -> int:
        """Retry every still-pending delivery once, the oldest first. Returns how many remain pending
        afterward."""
        pending = self.store.get_all()
        for key in sorted(pending, key=lambda k: pending[k].get("queued_at", 0)):
            with self._lock:
                if key in self._sending:
                    continue
                self._sending.add(key)
            try:
                self._attempt(key, pending[key])
            finally:
                self._sent(key)
        return self.pending_count()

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

    def _attempt(self, key: str, record: dict) -> None:
        record["attempts"] = record.get("attempts", 0) + 1
        try:
            headers = self.sign(record["url"], record["event"]) if self.sign else {}
            code = self.poster(record["url"], record["event"], headers)
            if code < 400:
                self._drop(key)
                logger.info("callback %s delivered (attempt %d) -> %s", key, record["attempts"], code)
                return
            logger.warning("callback %s got %d (attempt %d)", key, code, record["attempts"])
        except Exception as e:  # noqa: BLE001 — whatever stopped the delivery, it is tried again
            logger.warning("callback %s delivery failed (attempt %d): %s", key, record["attempts"], e)

        age = self.clock.now() - record.setdefault("queued_at", self.clock.now())
        if age >= KEEP_SEC or (self.max_attempts and record["attempts"] >= self.max_attempts):
            event = record["event"]
            logger.error("runtime_event_dropped workload=%s state=%s attempts=%d age_sec=%d",
                         event.get("workloadId"), event.get("state"), record["attempts"], age)
            self._drop(key)
            return
        self._keep(key, record)


def http_poster(url: str, payload: dict, headers: dict) -> int:
    """POST the event with httpx and return the status."""
    import httpx

    return httpx.post(url, json=payload, headers=headers, timeout=10.0).status_code


def _text(value) -> str:
    return value.decode() if isinstance(value, (bytes, bytearray)) else value
