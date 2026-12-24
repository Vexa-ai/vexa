"""transcript.v1 egress adapter — redis stream + pub/sub.

Mirrors ``meetings/bot/src/adapters/transcript-redis.ts`` (the TS bot's own transcript sink) wire
shape byte-for-byte, so the collector [Py] and the gateway's live ``/ws`` forward Discord segments
identically to every other platform's:

  1. STREAM ``transcription_segments`` (XADD) — the durable feed the collector consumes. The
     collector's ``ingest`` requires the envelope ``{type, meeting_id, segments:[...]}``.
  2. PUB/SUB ``tc:meeting:{meetingId}:mutable`` — the live channel the gateway forwards to the
     dashboard.

Injected with a minimal redis surface (``xadd``/``publish``) so this is offline-testable with a
fake or with ``fakeredis.aioredis`` — no live redis required.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any, Optional, Protocol

#: The redis stream the collector consumes (durable transcript.v1 feed).
TRANSCRIPTION_STREAM = "transcription_segments"


def entry_auth(token: Optional[str], payload: str) -> dict[str, str]:
    """The fields that authenticate one stream entry to the collector, which drops an entry without
    them: ``auth`` (the token's header.payload) and ``sig`` (HMAC-SHA256 of the payload under the whole
    token). The same as ``entryAuth`` in ``meetings/bot/src/adapters/transcript-redis.ts``."""
    parts = (token or "").split(".")
    if len(parts) != 3 or not all(parts):
        return {}
    sig = hmac.new(token.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return {"auth": f"{parts[0]}.{parts[1]}", "sig": sig}


def mutable_channel(meeting_id: Any) -> str:
    """The pubsub channel the gateway's ``/ws`` forwards to the dashboard."""
    return f"tc:meeting:{meeting_id}:mutable"


class RedisTranscriptClient(Protocol):
    async def xadd(self, name: str, fields: dict[str, str]) -> Any: ...
    async def publish(self, channel: str, message: str) -> Any: ...


class TranscriptSink:
    """The live transcript sink. ``publish`` XADDs the durable feed AND publishes the live mutable
    channel for one segment — the same two-leg fan-out the TS bot's adapter performs."""

    def __init__(self, client: RedisTranscriptClient, meeting_id: Any, native_meeting_id: Optional[str] = None,
                 token: Optional[str] = None):
        self._token = token
        self._client = client
        self._meeting_id = meeting_id
        self._native_meeting_id = native_meeting_id
        self._channel = mutable_channel(meeting_id)

    async def publish(self, segment: dict) -> None:
        payload = json.dumps(
            {
                "type": "transcription",
                "meeting_id": self._meeting_id,
                "native_meeting_id": self._native_meeting_id,
                "segments": [segment],
            }
        )
        await self._add(payload)
        msg = json.dumps({"type": "transcript", "meeting": {"id": self._meeting_id}, "segment": segment})
        await self._client.publish(self._channel, msg)

    async def not_supported(self, action: str, act_id: Any = None) -> None:
        """The answer to a command this bot cannot carry out, on the same signed stream. A chat send that
        carried an ``id`` is told as that send's outcome."""
        body = ({"type": "chat_send_result", "id": act_id, "posted": False, "reason": "unsupported_platform"}
                if action == "chat_send" and isinstance(act_id, str) and act_id
                else {"type": "act_result", "action": action, "outcome": "not_supported"})
        await self._add(json.dumps({**body, "meeting_id": self._meeting_id}))

    async def _add(self, payload: str) -> None:
        await self._client.xadd(TRANSCRIPTION_STREAM, {"payload": payload, **entry_auth(self._token, payload)})
