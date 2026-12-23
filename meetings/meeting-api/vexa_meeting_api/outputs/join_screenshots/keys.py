"""Where a join screenshot lives in the object store: one key per bot session, which is one join attempt."""
from __future__ import annotations

#: Its own keyspace in the recordings store; never part of a meeting's recordings.
JOIN_SCREENSHOT_PREFIX = "join-evidence/"


def screenshot_key(*, meeting_id: int, session_uid: str) -> str:
    return f"{JOIN_SCREENSHOT_PREFIX}{int(meeting_id)}/{session_uid}.png"


def meeting_prefix(meeting_id: int) -> str:
    """Every attempt's screenshot of one meeting sits under this prefix."""
    return f"{JOIN_SCREENSHOT_PREFIX}{int(meeting_id)}/"
