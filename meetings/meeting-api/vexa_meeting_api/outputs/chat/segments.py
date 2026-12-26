"""Chat lines as they are stored and shown: transcript.v1 segments with `source: "chat"`.

There is no separate chat store. A chat line is a point-in-time segment (speaker = the sender,
start == end = when it was sent), and this file is the one place that cuts chat out of a
transcript and shapes it for the API and the live socket.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from vexa_meeting_api.outputs.transcripts.segment_time import EPOCH_THRESHOLD_S

CHAT_SOURCE = "chat"


def chat_channel(meeting_id: int) -> str:
    """The pubsub channel the gateway `/ws` subscribes per meeting for chat frames."""
    return f"va:meeting:{meeting_id}:chat"


def is_chat(seg: dict) -> bool:
    return isinstance(seg, dict) and seg.get("source") == CHAT_SOURCE


def _timestamp_ms(seg: dict) -> Optional[int]:
    start = seg.get("start")
    try:
        start = float(start) if start is not None else None
    except (TypeError, ValueError):
        start = None
    if start is not None and start >= EPOCH_THRESHOLD_S:
        return round(start * 1000)
    absolute = seg.get("absolute_start_time")
    if isinstance(absolute, str) and absolute:
        try:
            return round(datetime.fromisoformat(absolute.replace("Z", "+00:00")).timestamp() * 1000)
        except ValueError:
            pass
    return round(start * 1000) if start is not None else None


def chat_message(seg: dict) -> dict:
    """One chat segment as an api.v1 `ChatMessage`.

    `timestamp` is epoch milliseconds. `is_from_bot` is always false: transcript.v1 does not
    mark the author as the bot, so a line the bot sent and then captured looks like anyone's."""
    return {
        "sender": seg.get("speaker") or "",
        "text": seg.get("text") or "",
        "timestamp": _timestamp_ms(seg) or 0,
        "is_from_bot": False,
    }


def chat_messages(segments: list) -> list[dict]:
    """Every chat segment among `segments` as `ChatMessage` rows, oldest first."""
    chats = [s for s in segments or () if is_chat(s)]
    rows = [(chat_message(s), str(s.get("segment_id") or "")) for s in chats]
    rows.sort(key=lambda r: (r[0]["timestamp"], r[1]))
    return [msg for msg, _sid in rows]


def chat_frame(seg: dict, *, meeting_id: int, native_id: Optional[str],
               platform: Optional[str]) -> dict:
    """The same message as a ws.v1 `ChatMessage` frame. `meeting` names the meeting as the
    transcript frame does, so a client following several meetings can route it."""
    return {
        "type": "chat_message",
        "meeting": {"id": meeting_id, "native_id": native_id, "platform": platform},
        **chat_message(seg),
    }
