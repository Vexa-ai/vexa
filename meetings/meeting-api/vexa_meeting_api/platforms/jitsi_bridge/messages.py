"""Jitsi's messages, read with care, and the entries the bot reads from the meeting's stream.

The messages are the videobridge's published ones (links in the README). Each is a JSON object with ``event``; one we
do not know is ignored, since the bridge adds new ones. Numbers come as decimal strings.
"""
from __future__ import annotations

import base64
import binascii
import json
import re
import unicodedata
from typing import Any, Optional

#: An Opus packet travels in one RTP packet, far under this.
MAX_PACKET_CHARS = 8 * 1024
MAX_NAME_CHARS = 128
_TAG = re.compile(r"[A-Za-z0-9_.:-]{1,128}")
_NUMBER = re.compile(r"[0-9]{1,18}")
_BEFORE = re.compile(r"-[0-9]{1,18}")


class BadMessage(ValueError):
    """Not a message of this protocol."""


def read(text: Optional[str]) -> dict:
    try:
        message = json.loads(text or "")
    except (ValueError, RecursionError):
        raise BadMessage() from None
    if not isinstance(message, dict) or not isinstance(message.get("event"), str):
        raise BadMessage()
    return message


def pong(message: dict) -> Optional[str]:
    """The answer to a ``ping``, with its id. Without it the bridge takes the connection for lost."""
    number = message.get("id")
    if not isinstance(number, int) or isinstance(number, bool):
        return None
    return json.dumps({"event": "pong", "id": number})


def start_entry(message: dict, connection: str) -> dict:
    """A stream of sound begins, or begins again: its tag, and the participant it is of."""
    start = _object(message, "start")
    media_format = start.get("mediaFormat")
    encoding = media_format.get("encoding") if isinstance(media_format, dict) else None
    custom = start.get("customParameters")
    endpoint = custom.get("endpointId") if isinstance(custom, dict) else None
    entry: dict = {"c": connection, "start": _tag(start.get("tag")),
                   "opus": isinstance(encoding, str) and encoding.lower() == "opus"}
    if endpoint is not None:
        entry["who"] = _tag(endpoint)
    return entry


def media_entry(message: dict, connection: str) -> Optional[dict]:
    """One Opus packet: its place in the stream's order (``chunk``) and on the 48 kHz clock (``timestamp``). None for
    one from before the connection opened: the bridge numbers a late one below zero."""
    media = _object(message, "media")
    if any(_BEFORE.fullmatch(str(media.get(key))) for key in ("chunk", "timestamp")):
        return None
    payload = media.get("payload")
    if not isinstance(payload, str) or not payload or len(payload) > MAX_PACKET_CHARS:
        raise BadMessage()
    try:
        base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError):
        raise BadMessage() from None
    return {"c": connection, "tag": _tag(media.get("tag")), "n": _number(media.get("chunk")),
            "ts": _number(media.get("timestamp")), "opus": payload}


def person_entry(message: dict) -> dict:
    """A participant's name, from the server's own list of who is in the room. Empty: they have none."""
    person = _object(message, "participant")
    name = person.get("name")
    if name is not None and not isinstance(name, str):
        raise BadMessage()
    shown = "".join(c for c in name or "" if unicodedata.category(c)[0] != "C").strip()
    return {"who": _tag(person.get("endpointId")), "name": shown[:MAX_NAME_CHARS]}


def as_bytes(entry: dict) -> bytes:
    return json.dumps(entry, separators=(",", ":")).encode("ascii")


def _object(message: dict, key: str) -> dict:
    value = message.get(key)
    if not isinstance(value, dict):
        raise BadMessage()
    return value


def _tag(value: Any) -> str:
    if not isinstance(value, str) or not _TAG.fullmatch(value):
        raise BadMessage()
    return value


def _number(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, str)) or not _NUMBER.fullmatch(str(value)):
        raise BadMessage()
    return int(value)
