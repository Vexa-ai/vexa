"""One sweep of a retry queue: every waiting delivery is sent again, put back, or dead-lettered.

An entry is never held only in memory. It moves queue -> processing list -> (gone | queue | dead
letter), each move written to Redis before the previous place is cleared, so a crash duplicates
a delivery and never loses one. Receivers dedupe on `event_id`.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import AbstractSet, Any, Awaitable, Callable, Optional, Sequence
from urllib.parse import urlsplit
from uuid import uuid4

from vexa_meeting_api.events.webhooks.attempt import Attempt, Outcome, post_signed
from vexa_meeting_api.events.webhooks.ledger import build_delivery_record
from vexa_meeting_api.events.webhooks.ports import Transport
from vexa_meeting_api.events.webhooks.retry_queue import (
    BACKOFF_SCHEDULE,
    DEAD_LETTER_KEY,
    DEAD_LETTER_MAX,
    MAX_AGE_SECONDS,
    PROCESSING_KEY,
    RETRY_QUEUE_KEY,
)
from vexa_meeting_api.machinery.infra.logs import log_event

# How long an entry may sit in the processing list before it is taken for orphaned.
# Must stay well above the transport timeout, or a slow live send is sent twice.
DEFAULT_LEASE_SECONDS = 60.0

# The failed sends in which the host gave no answer at all.
_NO_ANSWER = ("transport_timeout", "transport_connection_error")

# Written on an entry while it sits in the processing list: the lease clock, and a token that makes
# the row unique so that clearing it clears exactly this one.
_CLAIM_AT = "_claimed_at"
_CLAIM_TOKEN = "_claim"


#: Why an entry older than `MAX_AGE_SECONDS` is given up, unsent.
AGED_OUT = "max_age_exceeded"


async def drain_retry_queue(
    redis: Any,
    transport: Transport,
    *,
    now: Optional[float] = None,
    lease: float = DEFAULT_LEASE_SECONDS,
    key: str = RETRY_QUEUE_KEY,
    processing_key: str = PROCESSING_KEY,
    dead_letter_key: str = DEAD_LETTER_KEY,
    entry_filter: Optional[Callable[[dict], dict]] = None,
    schedule: Sequence[float] = BACKOFF_SCHEDULE,
    passing: AbstractSet[int] = frozenset(),
    on_outcome: Optional[Callable[[dict, str, Attempt], Awaitable[None]]] = None,
) -> int:
    """Process every entry in the queue once; returns how many were sent or dropped.

    `entry_filter` rewrites each stored entry before any use of it, so what is sent, put
    back or dead-lettered is always the filtered one. `schedule` holds the waits between tries, and
    `passing` the refusals that are tried again (`post_signed`). `now` drives the clock in a test.
    `on_outcome(entry, "delivered" | "failed", attempt)` is told each entry a send finished, and each entry
    given up for its age, with an attempt that sent nothing (`error` is `AGED_OUT`); what it raises is logged
    and changes nothing of the queue.

    A receiver (host and path) that did not answer (a timeout, a refused connection) is not tried again in
    the same pass: its other entries go back unsent, as they were, so one silent receiver does not hold up
    the rest, nor other receivers on the same host.
    """
    clock = time.time() if now is None else now
    lists = _Lists(key, processing_key, dead_letter_key)
    await _reclaim_stale_processing(redis, lists, now=clock, lease=lease)

    processed = 0
    silent: set[tuple[str, str]] = set()  # held in this pass only: a path can carry a token
    for _ in range(await redis.llen(key)):
        claim = await _claim_next(redis, lists, clock, entry_filter)
        if claim is None:
            break
        if claim.entry is None:  # unreadable: already dropped
            processed += 1
            continue
        if _expired(claim.entry, clock):
            processed += 1
            await _dead_letter(redis, lists, claim.entry, reason=AGED_OUT, now=clock)
            await _release(redis, lists, claim)
            await _tell(on_outcome, claim.entry, "failed", Attempt(outcome=Outcome.RETRYABLE, error=AGED_OUT))
            continue
        if not _due(claim.entry, clock) or _receiver(claim.entry.get("url")) in silent:
            await _put_back(redis, lists, claim, claim.waiting)
            continue

        attempt = await _send(claim.entry, transport, passing)
        processed += 1
        if attempt.error in _NO_ANSWER:
            silent.add(_receiver(claim.entry.get("url")))
        if attempt.outcome is Outcome.DELIVERED:
            await _release(redis, lists, claim)
            await _tell(on_outcome, claim.entry, "delivered", attempt)
        elif attempt.outcome is Outcome.REFUSED:  # the next try would get the same answer
            await _dead_letter(redis, lists, claim.entry, reason="non_retryable_status", now=clock, last=attempt)
            await _release(redis, lists, claim)
            await _tell(on_outcome, claim.entry, "failed", attempt)
        elif _schedule_exhausted(claim.entry, schedule):
            await _dead_letter(redis, lists, claim.entry, reason="schedule_exhausted", now=clock, last=attempt)
            await _release(redis, lists, claim)
            await _tell(on_outcome, claim.entry, "failed", attempt)
        else:
            await _put_back(redis, lists, claim, json.dumps(_rescheduled(claim.entry, clock, schedule)))
    return processed


async def _tell(on_outcome, entry: dict, outcome: str, attempt: Attempt) -> None:
    if on_outcome is None:
        return
    try:
        await on_outcome(entry, outcome, attempt)
    except Exception as e:  # noqa: BLE001 — the delivery is settled whether or not it is told
        log_event("webhook_retry_outcome_unrecorded", audience="system", level="warning",
                  span="webhook.retry_drain", fields={"error": type(e).__name__})


def ledger_writer(ledger: Any, owner_of: Callable[[int], Awaitable[Any]]):
    """An `on_outcome` that writes a retried delivery's outcome to its meeting owner's delivery history, the
    rows the first send wrote. The owner is read from the meeting the entry's label names; an entry of no
    meeting, or of a meeting that is gone, is written nowhere."""

    async def write(entry: dict, outcome: str, attempt: Attempt) -> None:
        kind, _, meeting = str(entry.get("label") or "").partition(":")
        if kind != "meeting" or not meeting.isascii() or not meeting.isdigit():
            return
        user_id = await owner_of(int(meeting))
        if user_id is None:
            return
        payload = entry.get("payload") if isinstance(entry.get("payload"), dict) else {}
        await ledger.record(user_id, build_delivery_record(
            event_type=payload.get("event_type"), event_id=payload.get("event_id"),
            target_host=_host(entry.get("url")), outcome=outcome, status_code=attempt.status_code,
            attempt=entry.get("attempt", 0) + (0 if attempt.error == AGED_OUT else 1), meeting_id=int(meeting)))

    return write


@dataclass(frozen=True)
class _Lists:
    queue: str
    processing: str
    dead_letter: str


@dataclass(frozen=True)
class _Claim:
    entry: Optional[dict]  # None when the stored bytes were not an entry
    stamped: str = ""      # the entry exactly as it sits in the processing list
    waiting: str = ""      # the entry as it goes back to the queue when it is not due yet


async def _reclaim_stale_processing(redis: Any, lists: _Lists, *, now: float, lease: float) -> int:
    """Return entries a crashed sweep left in the processing list to the queue; live ones stay."""
    reclaimed = 0
    for raw in await redis.lrange(lists.processing, 0, -1):
        try:
            entry = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            await redis.lrem(lists.processing, 1, raw)  # unreadable: it must not stop the pass
            continue
        claimed_at = entry.get(_CLAIM_AT)
        # Never stamped means the crash came between the move and the stamp.
        if claimed_at is not None and (now - claimed_at) <= lease:
            continue
        entry.pop(_CLAIM_AT, None)
        entry.pop(_CLAIM_TOKEN, None)
        await redis.rpush(lists.queue, json.dumps(entry))
        await redis.lrem(lists.processing, 1, raw)
        reclaimed += 1
    return reclaimed


async def _claim_next(
    redis: Any, lists: _Lists, clock: float,
    entry_filter: Optional[Callable[[dict], dict]],
) -> Optional[_Claim]:
    """Move one entry from the queue's tail into the processing list, filter it, stamp it with the lease clock."""
    raw = await redis.rpoplpush(lists.queue, lists.processing)
    if raw is None:
        return None
    try:
        entry = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        await redis.lrem(lists.processing, 1, raw)
        return _Claim(entry=None)
    waiting = raw
    if entry_filter is not None:
        entry = entry_filter(entry)
        waiting = json.dumps(entry)
    stamped = json.dumps({**entry, _CLAIM_AT: clock, _CLAIM_TOKEN: uuid4().hex})
    await redis.lset(lists.processing, 0, stamped)  # the row just moved is at the head
    return _Claim(entry=entry, stamped=stamped, waiting=waiting)


def _expired(entry: dict, clock: float) -> bool:
    """Older than `MAX_AGE_SECONDS`."""
    return clock - entry.get("created_at", 0) > MAX_AGE_SECONDS


def _due(entry: dict, clock: float) -> bool:
    """Its `next_retry_at` has passed."""
    return entry.get("next_retry_at", 0) <= clock


async def _send(entry: dict, transport: Transport, passing: AbstractSet[int]) -> Attempt:
    """One more signed POST of the stored envelope."""
    return await post_signed(transport, entry["url"], entry["payload"], entry.get("webhook_secret"),
                             passing=passing)


def _schedule_exhausted(entry: dict, schedule: Sequence[float]) -> bool:
    """No wait left in the schedule after this attempt."""
    return entry.get("attempt", 0) + 1 >= len(schedule)


def _rescheduled(entry: dict, clock: float, schedule: Sequence[float]) -> dict:
    """The entry with `attempt` raised and `next_retry_at` set from the schedule."""
    # The first wait was set when the entry was queued, so the next one is at attempt + 1.
    following = entry.get("attempt", 0) + 1
    return {**entry, "attempt": following, "next_retry_at": clock + schedule[following]}


async def _put_back(redis: Any, lists: _Lists, claim: _Claim, entry: str) -> None:
    """Push to the queue's head, then clear the claim. Head, because the sweep claims from the tail."""
    await redis.lpush(lists.queue, entry)
    await redis.lrem(lists.processing, 1, claim.stamped)


async def _release(redis: Any, lists: _Lists, claim: _Claim) -> None:
    """Clear the claim: the entry is finished."""
    await redis.lrem(lists.processing, 1, claim.stamped)


async def _dead_letter(
    redis: Any, lists: _Lists, entry: dict, *, reason: str, now: float, last: Optional[Attempt] = None,
) -> None:
    """Keep the lost delivery in the capped dead-letter list and log `webhook_dead_lettered` (host only)."""
    status_code = last.status_code if last else None
    error = last.error if last else None
    record = {
        "url": entry.get("url"),
        "payload": entry.get("payload"),
        "label": entry.get("label", ""),
        "attempts": entry.get("attempt", 0),
        "reason": reason,
        "last_status_code": status_code,
        "last_error": error,
        "created_at": entry.get("created_at"),
        "dead_lettered_at": now,
    }
    if entry.get("metadata"):
        record["metadata"] = entry["metadata"]
    await redis.rpush(lists.dead_letter, json.dumps(record))
    await redis.ltrim(lists.dead_letter, -DEAD_LETTER_MAX, -1)
    log_event(
        "webhook_dead_lettered", audience="system", level="warning",
        span="webhook.retry_drain",
        fields={
            "target_host": _host(record["url"]), "label": record["label"],
            "attempts": record["attempts"], "reason": reason,
            "last_status_code": status_code, "last_error": error,
            "created_at": record["created_at"],
        },
    )


def _receiver(url: Any) -> tuple[str, str]:
    """Host and path: the one endpoint a URL names, without its query."""
    try:
        parts = urlsplit(str(url or ""))
        return parts.hostname or "?", parts.path
    except ValueError:
        return "?", ""


def _host(url: Any) -> str:
    """The host alone: a URL can carry a token."""
    try:
        return urlsplit(str(url or "")).hostname or "?"
    except ValueError:
        return "?"
