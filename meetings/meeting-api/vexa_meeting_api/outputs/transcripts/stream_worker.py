"""The consumer of the bots' segment stream: read a batch, take over a batch a dead replica left,
and forget consumers that are gone. Each function is one bounded step; the caller runs the loop.
"""
from __future__ import annotations

import base64
import hmac
import json
import os
import re

from vexa_meeting_api.doors.inbound.meeting_token import sign, verify_meeting_token
from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.outputs.transcripts import segment_entry
from vexa_meeting_api.outputs.transcripts.ingest import ingest
from vexa_meeting_api.outputs.transcripts.pipeline_settings import SETTINGS
from vexa_meeting_api.outputs.transcripts.ports import RedisBus, TranscriptStore

STREAM_NAME = "transcription_segments"
CONSUMER_GROUP = "collector_group"
RECLAIM_MIN_IDLE_MS = SETTINGS.reclaim_min_idle_ms

#: The one form a ``sig`` has: an HMAC-SHA256 hexdigest, lowercase.
_SIG_FORM = re.compile(r"[0-9a-f]{64}")


async def consume_segments(
    store: TranscriptStore,
    redis: RedisBus,
    *,
    stream: str = STREAM_NAME,
    group: str = CONSUMER_GROUP,
    consumer: str = SETTINGS.consumer,
    count: int = 10,
) -> int:
    """Drain one batch: read, admit, ingest, acknowledge. Returns the segments stored."""
    batch = await redis.read_segments(group=group, consumer=consumer, stream=stream, count=count)
    return await _ingest_and_ack(store, redis, batch, stream=stream, group=group)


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
) -> int:
    """Take over entries a crashed replica was handed and never acknowledged, and drain them the way
    ``consume_segments`` does, so every entry is processed at least once. An entry a live replica
    holds has idled far less than ``min_idle_ms`` and is not taken. One bounded claim per call; the
    next call continues. Returns the segments stored."""
    orphans = await redis.reclaim_orphans(
        group=group, stream=stream, consumer=consumer, min_idle_ms=min_idle_ms, count=count
    )
    total = await _ingest_and_ack(store, redis, orphans, stream=stream, group=group)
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
                          stream: str, group: str) -> int:
    """Ingest each admitted entry, then acknowledge the batch. A refused entry is acknowledged too:
    it will never be admitted, and left pending it would come back on every reclaim."""
    total = 0
    acked: list[str] = []
    for message_id, fields in batch:
        if admitted(fields):
            total += await ingest(store, redis, fields)
        else:
            _log_refused(message_id)
        acked.append(message_id)
    if acked:
        await redis.ack(group=group, stream=stream, message_ids=acked)
    return total


def admitted(fields: dict) -> bool:
    """Whether an entry was written by a session whose meeting token names the meeting the entry
    speaks for. Every bot writes to the one stream, so the stream cannot say this itself. Never
    raises: an entry that cannot be read or verified is refused, so it cannot stall its batch."""
    try:
        return _verify_entry(fields)
    except Exception:  # noqa: BLE001 — any fault reading an entry is a refusal
        return False


def _verify_entry(fields: dict) -> bool:
    """The check itself. The entry carries the token's ``header.payload`` (``auth``) and a signature
    of its payload keyed with the whole token (``sig``). The token is rebuilt here from ``auth`` and
    the minting secret, so the bearer never enters Redis; the entry is admitted when the token
    verifies, the signature matches and the payload's meeting is the token's."""
    auth, sig, payload = fields.get("auth"), fields.get("sig"), fields.get("payload")
    secret = os.environ.get("MEETING_TOKEN_SECRET")
    if not (isinstance(auth, str) and isinstance(sig, str) and isinstance(payload, str) and secret):
        return False
    if not _SIG_FORM.fullmatch(sig):
        return False
    if auth.count(".") != 1:
        return False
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


def _log_refused(message_id: str) -> None:
    """Log ``segment_entry_refused``. A log that cannot be written stops nothing."""
    try:
        log_event("segment_entry_refused", audience="system", level="warning",
                  span="collector.ingest", fields={"message_id": message_id})
    except Exception:  # noqa: BLE001
        pass
