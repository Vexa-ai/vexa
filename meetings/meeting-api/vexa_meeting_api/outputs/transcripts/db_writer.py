"""Flush live segments from Redis to Postgres. Segments land in a per-meeting Redis hash first;
this writer is what makes them durable.

A segment is flushed once it has stopped changing; a meeting that ended is flushed whole. A segment
rewritten after that enters the hash again and lands as an update of the same row.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Optional

from vexa_meeting_api.machinery.infra.logs import fault_trace
from vexa_meeting_api.outputs.transcripts.open_drafts import is_csrc
from vexa_meeting_api.outputs.transcripts.pipeline_settings import SETTINGS

log = logging.getLogger("meeting_api.collector.db_writer")

#: The set of meetings with segments in flight, written in the same transaction as each hash.
ACTIVE_MEETINGS_KEY = "active_meetings"


async def db_writer_tick(
    redis_c,
    sink,
    *,
    immutability_threshold: Optional[float] = None,
    now: Optional[datetime] = None,
    reconcile: bool = False,
) -> int:
    """One sweep: flush every meeting that has segments in flight, then trim the stream. Returns the
    segments stored. One meeting's failure is logged and does not stop the rest.

    ``reconcile`` also scans for hashes the active set does not list. The scan walks the whole
    keyspace, so the loop asks for it at start-up and every few minutes, not every tick."""
    total = 0
    for meeting_id in await _meetings_in_flight(redis_c, reconcile=reconcile):
        try:
            total += await flush_meeting_segments(
                redis_c, sink, meeting_id, immutability_threshold=immutability_threshold, now=now,
            )
        except Exception as e:  # noqa: BLE001 — the next tick retries
            log.error("db-writer flush failed for meeting %s: %s", meeting_id, fault_trace(e))
    await _trim_segments_stream_logged(redis_c, now)
    return total


async def flush_meeting_segments(
    redis_c,
    sink,
    meeting_id: int,
    *,
    immutability_threshold: Optional[float] = None,
    now: Optional[datetime] = None,
) -> int:
    """Flush one meeting's settled segments to ``sink`` (``upsert_segments``). Returns the count
    stored. A threshold of 0 holds nothing back: no more updates are coming.

    Hash fields are removed only after the write is confirmed, and only those that still hold what was
    stored; a failed write leaves the hash as it was, re-arms its expiry and raises. A meeting whose
    transcript was deleted is dropped from Redis instead of stored."""
    threshold = SETTINGS.immutability_s if immutability_threshold is None else immutability_threshold
    hash_key = segments_hash_key(meeting_id)
    raw = await redis_c.hgetall(hash_key)
    if not raw:
        await _leave_if_drained(redis_c, hash_key, meeting_id)
        return 0
    batch, done_fields = _settled(raw, threshold, now or datetime.now(timezone.utc))
    if batch:
        # A check that cannot answer raises, which leaves the hash for the next tick.
        erased = getattr(sink, "transcript_erased", None)
        if erased is not None and await erased(meeting_id):
            return await _drop_erased(redis_c, hash_key, meeting_id)
        if not await _store_or_rearm(redis_c, sink, meeting_id, batch):
            # The transcript was deleted between the check and the write: the store wrote nothing.
            return await _drop_erased(redis_c, hash_key, meeting_id)
        # Before the fields leave the hash: when it fails, the next tick reads them again and tries again.
        await _drop_withdrawn(redis_c, sink, meeting_id, batch, raw)
    if done_fields:
        await _remove_unchanged(redis_c, hash_key, raw, done_fields)
    if await _leave_if_drained(redis_c, hash_key, meeting_id) and batch:
        await _settle_finalize_retry(sink, meeting_id)
    return len(batch)


async def finalize_meeting(redis_c, sink, meeting_id: int) -> int:
    """The flush at a meeting's end: everything still in the hash, drafts included, since no more
    updates are coming."""
    return await flush_meeting_segments(redis_c, sink, meeting_id, immutability_threshold=0)


def threshold_for(seg: dict, default_threshold: float) -> float:
    """The seconds this one segment must sit unchanged: the caller's threshold, or the shorter Teams
    hold for a finished Teams per-speaker segment, never a longer one than the caller asked for. A
    draft always serves the full hold, so it can never become a row that reads back as final."""
    if isinstance(seg, dict) and seg.get("completed") is True and is_csrc(seg):
        return min(default_threshold, SETTINGS.immutability_teams_csrc_confirmed_s)
    return default_threshold


def segments_hash_key(meeting_id) -> str:
    """The Redis hash of a meeting's segments in flight."""
    return f"meeting:{meeting_id}:segments"


async def _meetings_in_flight(redis_c, *, reconcile: bool) -> "list[int]":
    """Meeting ids in the active set, plus on ``reconcile`` every ``meeting:*:segments`` hash found."""
    ids: set[str] = set()
    try:
        ids.update(_s(m) for m in (await redis_c.smembers(ACTIVE_MEETINGS_KEY) or []))
    except Exception:  # noqa: BLE001 — a due scan still finds the hashes
        pass
    if reconcile:
        try:
            async for key in redis_c.scan_iter(match="meeting:*:segments"):
                parts = _s(key).split(":")
                if len(parts) == 3:
                    ids.add(parts[1])
        except Exception:  # noqa: BLE001
            pass
    found = []
    for raw_id in ids:
        try:
            found.append(int(raw_id))
        except (TypeError, ValueError):
            continue
    return found


def _settled(raw: dict, threshold: float, now: datetime) -> "tuple[list[dict], list]":
    """The segments of a hash that have stopped changing, and the fields to remove once they are
    stored: theirs, and those that hold no words or cannot be read, which are never stored."""
    batch: list[dict] = []
    done_fields: list = []
    for field, value in raw.items():
        try:
            seg = json.loads(_s(value))
        except (json.JSONDecodeError, TypeError, ValueError):
            done_fields.append(field)
            continue
        updated_at = _parse_updated_at(seg.get("updated_at"))
        hold = threshold_for(seg, threshold)
        if hold > 0 and updated_at is not None and updated_at >= (now - timedelta(seconds=hold)):
            continue
        done_fields.append(field)
        if not (seg.get("text") or "").strip():
            continue
        batch.append(seg if seg.get("segment_id") else {**seg, "segment_id": _s(field)})
    return batch, done_fields


async def _drop_erased(redis_c, hash_key: str, meeting_id: int) -> int:
    """A meeting whose transcript was deleted: its segments in flight are dropped, never stored."""
    await redis_c.delete(hash_key)
    await _leave_active_set(redis_c, meeting_id)
    return 0


async def _store_or_rearm(redis_c, sink, meeting_id: int, batch: list[dict]) -> bool:
    """Store the batch. Returns False when the store refused it because the meeting's transcript is
    deleted. When the store fails, re-arm the hash's expiry and raise: an ended meeting gets no
    more appends, so a store that is down longer than the expiry would lose what is left."""
    try:
        return await sink.upsert_segments(meeting_id, batch) is not False
    except Exception:
        try:
            await redis_c.expire(segments_hash_key(meeting_id), int(os.environ.get("REDIS_SEGMENT_TTL", "3600")))
        except Exception:  # noqa: BLE001 — the store's error matters more
            pass
        raise


#: Tries to remove the stored fields while other writes reach the hash; the fields left are flushed again.
_REMOVE_TRIES = 5


async def _remove_unchanged(redis_c, hash_key: str, read: dict, fields: list) -> None:
    """Remove the ``fields`` whose value is still the one in ``read``. A segment rewritten since the read
    stays in the hash, and the next tick stores the new text."""
    from redis.exceptions import WatchError

    async with redis_c.pipeline(transaction=True) as pipe:
        for _ in range(_REMOVE_TRIES):
            try:
                await pipe.watch(hash_key)
                now = await pipe.hmget(hash_key, fields)
                unchanged = [f for f, value in zip(fields, now) if value == read[f]]
                pipe.multi()
                if unchanged:
                    pipe.hdel(hash_key, *unchanged)
                await pipe.execute()
                return
            except WatchError:
                continue


async def _drop_withdrawn(redis_c, sink, meeting_id: int, batch: list[dict], read: dict) -> None:
    """Delete the rows just stored of segments the bot withdrew after they were written: a withdrawal that ran
    while this flush held its copy, or one whose removal from the hash failed. A segment written again since
    is in the hash, and the next flush stores it over the row."""
    withdrawn_of = getattr(sink, "retracted_segments", None)
    if withdrawn_of is None:
        return
    withdrawn = await withdrawn_of(meeting_id)
    stale = [s["segment_id"] for s in batch
             if _later(_parse_updated_at(withdrawn.get(s["segment_id"])), _parse_updated_at(s.get("updated_at")))]
    if not stale:
        return
    as_read = {_s(field): value for field, value in read.items()}
    live = await redis_c.hmget(segments_hash_key(meeting_id), stale)
    gone = [sid for sid, value in zip(stale, live) if value is None or value == as_read.get(sid)]
    if gone:
        await sink.delete_segments(meeting_id, gone)


def _later(at: Optional[datetime], than: Optional[datetime]) -> bool:
    return at is not None and than is not None and at > than


async def _settle_finalize_retry(sink, meeting_id: int) -> None:
    """A finalize that failed left its flag on the meeting; this flush made the transcript whole, so
    the store clears the flag. Best-effort: the words are stored."""
    settle = getattr(sink, "settle_finalize_retry", None)
    if settle is None:
        return
    try:
        await settle(meeting_id)
    except Exception as e:  # noqa: BLE001
        log.error("db-writer: settling the finalize retry failed for meeting %s: %s", meeting_id, fault_trace(e))


async def _leave_if_drained(redis_c, hash_key: str, meeting_id: int) -> bool:
    """Take the meeting out of the active set while its hash is empty, the check and the removal in one
    transaction: a segment written in between ends the transaction and keeps the meeting in the set,
    so the next tick flushes it. Returns whether the hash was empty. A Redis error before the hash was
    read answers False and leaves the meeting in the set; a failed removal after it was read empty
    answers True, since set upkeep is best-effort."""
    from redis.exceptions import WatchError

    try:
        async with redis_c.pipeline(transaction=True) as pipe:
            await pipe.watch(hash_key)
            if await pipe.hlen(hash_key):
                return False
            pipe.multi()
            pipe.srem(ACTIVE_MEETINGS_KEY, str(meeting_id))
            try:
                await pipe.execute()
            except WatchError:
                return False
            except Exception:  # noqa: BLE001 — the hash was empty
                pass
    except Exception:  # noqa: BLE001 — the next tick reads the hash again
        return False
    return True


async def _leave_active_set(redis_c, meeting_id: int) -> None:
    try:
        await redis_c.srem(ACTIVE_MEETINGS_KEY, str(meeting_id))
    except Exception:  # noqa: BLE001 — set upkeep is best-effort
        pass


async def _trim_segments_stream_logged(redis_c, now: Optional[datetime]) -> None:
    """Run the retention trim; a failure is logged, never raised."""
    try:
        now_ms = int((now or datetime.now(timezone.utc)).timestamp() * 1000)
        await _trim_segments_stream(redis_c, SETTINGS.stream_retention_s, now_ms)
    except Exception as e:  # noqa: BLE001
        log.error("segment stream retention trim failed: %s", type(e).__name__)


async def _trim_segments_stream(redis_c, retention_s: float, now_ms: int) -> None:
    """Trim the segment stream to entries newer than the retention floor, but never past an entry
    the consumer group has not finished: neither one handed out and unacknowledged, nor one not yet
    handed out. A group that is behind keeps its whole backlog."""
    from vexa_meeting_api.outputs.transcripts.stream_worker import CONSUMER_GROUP, STREAM_NAME

    floor = (max(0, now_ms - int(retention_s * 1000)), 0)  # time-based minid we would keep from
    try:
        oldest_pending = _pending_min_id(await redis_c.xpending(STREAM_NAME, CONSUMER_GROUP))
        if oldest_pending is not None:
            floor = min(floor, oldest_pending)
        last_delivered = await _group_last_delivered_id(redis_c, STREAM_NAME, CONSUMER_GROUP)
        if last_delivered is not None:
            # keep everything STRICTLY AFTER last-delivered (the UNDELIVERED lag); the last-delivered
            # entry itself is consumed, so the exclusive floor is (ms, seq+1).
            floor = min(floor, (last_delivered[0], last_delivered[1] + 1))
    except Exception:
        return  # no group/stream yet, or XINFO/XPENDING unsupported — do not risk a blind trim
    minid = f"{floor[0]}-{floor[1]}"
    try:
        await redis_c.xtrim(STREAM_NAME, minid=minid, approximate=True)
    except TypeError:
        await redis_c.xtrim(STREAM_NAME, minid=minid)  # older redis-py signature
    except Exception:
        pass


async def _group_last_delivered_id(redis_c, stream: str, group: str) -> "Optional[tuple[int, int]]":
    """The group's last-delivered-id — entries AFTER it are UNDELIVERED (the lag) and must survive."""
    for g in (await redis_c.xinfo_groups(stream)) or []:
        name = g.get("name") if isinstance(g, dict) else None
        if isinstance(name, (bytes, bytearray)):
            name = name.decode()
        if name == group:
            return _parse_stream_id(g.get("last-delivered-id"))
    return None


def _pending_min_id(pending) -> "Optional[tuple[int, int]]":
    """Oldest DELIVERED-but-un-acked id for the group, from an XPENDING summary, as (ms, seq)."""
    if not isinstance(pending, dict):
        return None
    return _parse_stream_id(pending.get("min"))


def _parse_stream_id(v) -> "Optional[tuple[int, int]]":
    """A redis stream id ``"<ms>-<seq>"`` → ``(ms, seq)`` for ordering; None if unparseable."""
    if v is None:
        return None
    if isinstance(v, (bytes, bytearray)):
        v = v.decode()
    try:
        ms, seq = str(v).split("-")
        return (int(ms), int(seq))
    except Exception:
        return None


def _parse_updated_at(raw: Optional[str]) -> Optional[datetime]:
    if not raw:
        return None
    try:
        s = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
        dt = datetime.fromisoformat(s)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except (ValueError, TypeError):
        return None


def _s(v) -> str:
    return v.decode() if isinstance(v, (bytes, bytearray)) else v
