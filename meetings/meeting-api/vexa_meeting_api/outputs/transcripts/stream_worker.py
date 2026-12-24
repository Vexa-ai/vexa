"""The consumer of the bots' segment stream: read a batch, take over a batch a dead replica left,
and forget consumers that are gone. Each function is one bounded step; the caller runs the loop.
"""
from __future__ import annotations

import base64
import hmac
import json
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Optional

from vexa_meeting_api.bots.commands import ActResults
from vexa_meeting_api.doors.inbound.meeting_token import sign, verify_meeting_token
from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.outputs.transcripts import segment_entry
from vexa_meeting_api.outputs.transcripts.ingest import ingest
from vexa_meeting_api.outputs.transcripts.pipeline_settings import SETTINGS
from vexa_meeting_api.outputs.transcripts.ports import RedisBus, TranscriptStore

STREAM_NAME = "transcription_segments"
CONSUMER_GROUP = "collector_group"
RECLAIM_MIN_IDLE_MS = SETTINGS.reclaim_min_idle_ms

#: An entry that fails through a fault of ours is tried again on each sweep, about once a minute,
#: until it is this old or was handed out this many times. Then it is given up, with an error logged.
RETRY_FOR = timedelta(hours=1)
MAX_DELIVERIES = 60
#: How many claims one sweep makes at most, so what waited out a fault is taken in soon after it.
CLAIMS_PER_SWEEP = 20

#: The one form a ``sig`` has: an HMAC-SHA256 hexdigest, lowercase.
_SIG_FORM = re.compile(r"[0-9a-f]{64}")


class TokenSecretMissing(Exception):
    """This service has no ``MEETING_TOKEN_SECRET``, so it cannot tell whose an entry is. Says
    nothing about the entry."""


async def consume_segments(
    store: TranscriptStore,
    redis: RedisBus,
    *,
    stream: str = STREAM_NAME,
    group: str = CONSUMER_GROUP,
    consumer: str = SETTINGS.consumer,
    count: int = 10,
    act_results: Optional[ActResults] = None,
) -> int:
    """Drain one batch: read, admit, ingest, acknowledge. Returns the segments stored."""
    batch = await redis.read_segments(group=group, consumer=consumer, stream=stream, count=count)
    stored, _ = await _ingest_and_ack(store, redis, batch, stream=stream, group=group,
                                     act_results=act_results)
    return stored


async def reclaim_segments(
    store: TranscriptStore,
    redis: RedisBus,
    *,
    stream: str = STREAM_NAME,
    group: str = CONSUMER_GROUP,
    consumer: str = SETTINGS.consumer,
    min_idle_ms: int = RECLAIM_MIN_IDLE_MS,
    ttl_ms: int = SETTINGS.consumer_ttl_ms,
    count: int = 10,
    act_results: Optional[ActResults] = None,
) -> int:
    """Take over entries nobody acknowledged, because a replica crashed on them or could not store
    them, and drain them the way ``consume_segments`` does, so every entry is processed at least
    once. An entry a live replica holds has idled far less than ``min_idle_ms`` and is not taken.
    Stops at the first claim that is not full or that leaves an entry waiting. Returns the segments
    stored."""
    total = 0
    for _ in range(CLAIMS_PER_SWEEP):
        waiting = await redis.reclaim_orphans(
            group=group, stream=stream, consumer=consumer, min_idle_ms=min_idle_ms, count=count
        )
        stored, left = await _ingest_and_ack(store, redis, waiting, stream=stream, group=group, again=True,
                                            act_results=act_results)
        total += stored
        if left or len(waiting) < count:
            break
    # After the reclaim, so a consumer whose batch is being drained in this call is not removed.
    await prune_idle_consumers(redis, stream=stream, group=group, consumer=consumer, ttl_ms=ttl_ms)
    return total


async def prune_idle_consumers(
    redis: RedisBus,
    *,
    stream: str = STREAM_NAME,
    group: str = CONSUMER_GROUP,
    consumer: str = SETTINGS.consumer,
    ttl_ms: int = SETTINGS.consumer_ttl_ms,
) -> int:
    """Remove consumers a restart left behind: every restart registers a new name and nothing else
    removes the old one. Removed only when it holds no unacknowledged entry and has been silent
    longer than ``ttl_ms``; never ``consumer`` itself. A Redis that cannot list consumers lists none.
    Returns how many were removed."""
    pruned = 0
    for info in await redis.list_consumers(group=group, stream=stream):
        if _abandoned(info, own_name=consumer, ttl_ms=ttl_ms):
            await redis.delete_consumer(group=group, stream=stream, consumer=info["name"])
            pruned += 1
    return pruned


async def _ingest_and_ack(store: TranscriptStore, redis: RedisBus, batch: "list[tuple[str, dict]]", *,
                          stream: str, group: str, again: bool = False,
                          act_results: Optional[ActResults] = None) -> "tuple[int, int]":
    """Ingest each admitted entry and acknowledge it once it is stored. ``again``: these entries were
    handed out before. Returns the segments stored and the entries left waiting.

    A refused entry is acknowledged too: it will never be admitted. An entry this service failed to
    check or store, because its key or Redis was not there, stays unacknowledged and is taken again by
    a later sweep, within ``RETRY_FOR`` and ``MAX_DELIVERIES``. One entry's fault does not hold up the
    others."""
    total = 0
    acked: list[str] = []
    for message_id, fields in batch:
        written_at = _written_at(message_id)
        try:
            if admitted(fields):
                total += await ingest(store, redis, fields, written_at=written_at if again else None,
                                      act_results=act_results)
            else:
                _log("segment_entry_refused", message_id=message_id)
        except Exception as e:  # noqa: BLE001 — a fault of ours, never the entry's
            if not (again and await _tried_enough(redis, message_id, written_at, stream=stream, group=group)):
                _log("segment_entry_left_pending", message_id=message_id, error=type(e).__name__)
                continue
            _log("segment_entry_given_up", level="error", message_id=message_id, error=type(e).__name__)
        acked.append(message_id)
    if acked:
        await redis.ack(group=group, stream=stream, message_ids=acked)
    return total, len(batch) - len(acked)


def _written_at(message_id: str) -> datetime:
    """When Redis took the entry in: the milliseconds its stream id begins with."""
    return datetime.fromtimestamp(int(message_id.split("-")[0]) / 1000, timezone.utc)


async def _tried_enough(redis: RedisBus, message_id: str, written_at: datetime, *, stream: str,
                        group: str) -> bool:
    if datetime.now(timezone.utc) - written_at >= RETRY_FOR:
        return True
    try:
        return await redis.times_delivered(group=group, stream=stream, message_id=message_id) >= MAX_DELIVERIES
    except Exception:  # noqa: BLE001 — a count that cannot be read gives nothing up
        return False


def admitted(fields: dict) -> bool:
    """Whether an entry was written by a session whose meeting token names the meeting the entry
    speaks for. Every bot writes to the one stream, so the stream cannot say this itself. An entry
    that cannot be read or verified is refused, so it cannot stall its batch. Raises only
    ``TokenSecretMissing``: a fault of ours is no refusal."""
    try:
        return _verify_entry(fields)
    except TokenSecretMissing:
        raise
    except Exception:  # noqa: BLE001 — any fault reading an entry is a refusal
        return False


def _verify_entry(fields: dict) -> bool:
    """The check itself. The entry carries the token's ``header.payload`` (``auth``) and a signature
    of its payload keyed with the whole token (``sig``). The token is rebuilt here from ``auth`` and
    the minting secret, so the bearer never enters Redis; the entry is admitted when the token
    verifies, the signature matches and the payload's meeting is the token's."""
    auth, sig, payload = fields.get("auth"), fields.get("sig"), fields.get("payload")
    if not (isinstance(auth, str) and isinstance(sig, str) and isinstance(payload, str)):
        return False
    if not _SIG_FORM.fullmatch(sig):
        return False
    if auth.count(".") != 1:
        return False
    secret = os.environ.get("MEETING_TOKEN_SECRET")
    if not secret:
        raise TokenSecretMissing
    token = f"{auth}.{_b64url(sign(auth.encode('ascii', 'replace'), secret))}"
    try:
        claims = verify_meeting_token(token, secret=secret)
        data = json.loads(payload)
        meeting_id = int(data.get("meeting_id"))
        token_meeting = int(claims.get("meeting_id"))
    except (ValueError, TypeError, AttributeError):
        return False
    expected = segment_entry.signature(token, payload)
    # Both sides are ASCII hex by now; compared as bytes, as compare_digest requires for anything else.
    signed = hmac.compare_digest(expected.encode("ascii"), sig.encode("ascii"))
    return signed and meeting_id == token_meeting


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _abandoned(info: dict, *, own_name: str, ttl_ms: int) -> bool:
    """A consumer other than this replica, holding nothing, silent longer than ``ttl_ms``."""
    name = info.get("name")
    return (bool(name) and name != own_name
            and int(info.get("pending") or 0) == 0
            and int(info.get("idle") or 0) > ttl_ms)


def _log(event: str, *, level: str = "warning", **fields: str) -> None:
    """One line on the ``collector.ingest`` span. A log that cannot be written stops nothing."""
    try:
        log_event(event, audience="system", level=level, span="collector.ingest", fields=fields)
    except Exception:  # noqa: BLE001
        pass
