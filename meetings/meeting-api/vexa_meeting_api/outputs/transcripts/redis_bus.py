"""The segment stream and the live channels, over ``redis.asyncio``."""
from __future__ import annotations

import json
import logging


log = logging.getLogger("meeting_api.collector.adapters")


def _decode_claimed(resp) -> "list[tuple[str, dict]]":
    """Normalize an XAUTOCLAIM response to ``[(message_id, fields), ...]`` (#636).

    redis-py returns ``[cursor, claimed]`` (older) or ``[cursor, claimed, deleted]`` (Redis 7+),
    where ``claimed`` is ``[(id, {field: value}), ...]``. Ids/keys/values are decoded from bytes so
    the drained fields match ``read_segments``' shape (``ingest`` reads ``fields['payload']``)."""
    if not resp or len(resp) < 2:
        return []
    claimed = resp[1] or []
    out: list[tuple[str, dict]] = []
    for message_id, fields in claimed:
        mid = message_id.decode() if isinstance(message_id, bytes) else message_id
        decoded = {
            (k.decode() if isinstance(k, bytes) else k):
            (v.decode() if isinstance(v, bytes) else v)
            for k, v in (fields or {}).items()
        }
        out.append((mid, decoded))
    return out


class RedisStreamBus:
    """``RedisBus`` over a ``redis.asyncio`` client — XREADGROUP the segments stream, XACK,
    PUBLISH ``tc:meeting:{id}:mutable``. Carve of ``collector/consumer.py`` + ``processors.py``."""

    def __init__(self, client):
        self._client = client
        self._reclaim_unsupported = False  # #636: log-once latch when the Redis lacks XAUTOCLAIM
        self._prune_unsupported = False  # #660: log-once latch when the Redis lacks XINFO CONSUMERS

    async def read_segments(self, *, group, consumer, stream, count=10):
        try:
            await self._client.xgroup_create(name=stream, groupname=group, id="0", mkstream=True)
        except Exception:
            pass  # BUSYGROUP — group already exists
        resp = await self._client.xreadgroup(
            groupname=group, consumername=consumer, streams={stream: ">"}, count=count
        )
        out: list[tuple[str, dict]] = []
        for _stream_name, messages in resp or []:
            for message_id, fields in messages:
                mid = message_id.decode() if isinstance(message_id, bytes) else message_id
                decoded = {
                    (k.decode() if isinstance(k, bytes) else k):
                    (v.decode() if isinstance(v, bytes) else v)
                    for k, v in fields.items()
                }
                out.append((mid, decoded))
        return out

    async def reclaim_orphans(self, *, group, stream, consumer, min_idle_ms, count=10):
        """#636: XAUTOCLAIM idle (crashed-replica) entries from the group's PEL into ``consumer``.
        Bounded (single call, ``count`` cap) — the returned cursor lets the next tick continue.

        XAUTOCLAIM needs **Redis >= 6.2**. On an older server (e.g. Redis 6.0, which the Lite image
        bundled — the #636 regression the v0.12.5 witness caught) the command is unknown; rather than
        crash the segment-consumer loop every tick, degrade to a **no-op** (return no reclaimed
        entries). The normal consume path (XREADGROUP) is unaffected; only cross-replica orphan
        recovery is unavailable until Redis is upgraded. Logged once."""
        from redis.exceptions import ResponseError

        try:
            await self._client.xgroup_create(name=stream, groupname=group, id="0", mkstream=True)
        except Exception:
            pass  # BUSYGROUP — group already exists
        try:
            resp = await self._client.xautoclaim(
                name=stream, groupname=group, consumername=consumer,
                min_idle_time=min_idle_ms, start_id="0-0", count=count,
            )
        except ResponseError as e:
            msg = str(e).lower()
            if "unknown command" in msg or "xautoclaim" in msg:
                if not self._reclaim_unsupported:
                    self._reclaim_unsupported = True
                    log.warning(
                        "XAUTOCLAIM unsupported on this Redis (needs >= 6.2) — #636 orphan reclaim "
                        "disabled; normal segment consumption is unaffected. Upgrade Redis to re-enable."
                    )
                return []
            raise
        return _decode_claimed(resp)

    async def times_delivered(self, *, group, stream, message_id) -> int:
        """XPENDING for the one entry: Redis counts each time it hands an entry out."""
        waiting = await self._client.xpending_range(
            name=stream, groupname=group, min=message_id, max=message_id, count=1)
        return int(waiting[0]["times_delivered"]) if waiting else 0

    async def list_consumers(self, *, group, stream):
        """#660: XINFO CONSUMERS → ``[{"name", "pending", "idle"}, ...]`` (idle in ms), the seam the
        reclaim sweep uses to find abandoned per-recreate ghost consumers.

        Degrades to ``[]`` on a Redis that rejects the command (NOGROUP before the group exists, or an
        ``unknown command`` on a server without XINFO CONSUMERS) — the SAME no-op-on-unsupported
        contract ``reclaim_orphans`` uses for XAUTOCLAIM, so consumer-pruning being unavailable never
        breaks the normal XREADGROUP consume path. Logged once."""
        from redis.exceptions import ResponseError

        try:
            resp = await self._client.xinfo_consumers(stream, group)
        except ResponseError as e:
            msg = str(e).lower()
            if "unknown command" in msg or "xinfo" in msg:
                if not self._prune_unsupported:
                    self._prune_unsupported = True
                    log.warning(
                        "XINFO CONSUMERS unsupported on this Redis — #660 ghost-consumer prune "
                        "disabled; normal segment consumption is unaffected. Upgrade Redis to re-enable."
                    )
                return []
            if "nogroup" in msg:
                return []  # group not created yet — nothing to prune
            raise
        out: list[dict] = []
        for entry in resp or []:
            info = {
                (k.decode() if isinstance(k, bytes) else k): v
                for k, v in entry.items()
            }
            name = info.get("name")
            out.append({
                "name": name.decode() if isinstance(name, bytes) else name,
                "pending": int(info.get("pending") or 0),
                "idle": int(info.get("idle") or 0),
            })
        return out

    async def delete_consumer(self, *, group, stream, consumer):
        """#660: XGROUP DELCONSUMER — returns the pending count the consumer held (0 for a ghost)."""
        return await self._client.xgroup_delconsumer(stream, group, consumer)

    async def ack(self, *, group, stream, message_ids):
        if message_ids:
            await self._client.xack(stream, group, *message_ids)

    async def publish(self, channel, data):
        return await self._client.publish(channel, data)

    async def xadd(self, stream, payload):
        """Append one entry to a redis STREAM under the ``payload`` field — the native transcript feed
        ``tc:meeting:{native}`` the collector owns as single writer (P23)."""
        return await self._client.xadd(stream, {"payload": json.dumps(payload)})

    async def settle_chat_send(self, request_id, *, meeting_id, posted, reason=None):
        """``RedisBus.settle_chat_send`` over the same Redis the chat-send route records in."""
        from vexa_meeting_api.outputs.chat.delivery import ChatDeliveryLedger

        return await ChatDeliveryLedger(self._client).settle(
            request_id, meeting_id=meeting_id, posted=posted, reason=reason)
