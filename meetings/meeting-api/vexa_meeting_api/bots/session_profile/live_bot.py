"""Is this session the live bot of its profile. A bot that a later one replaced, or whose meeting ended
long ago, reads and writes nothing."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from vexa_meeting_api.bots.session_profile.ports import SessionRows

#: How long after its meeting ended a bot may still write back: its teardown runs after its last
#: status report, so the write-back arrives once the meeting is already terminal.
WRITEBACK_GRACE_S = 600.0

_TERMINAL = ("completed", "failed")


async def newest_session_of_meeting(rows: SessionRows, session_uid: str) -> Optional[dict]:
    """The newest session of this session's meeting, in the shape of ``latest_auth_session`` and with
    the meeting's ``data``. Many bots share one account, so an account's bot is live per meeting."""
    row = await rows.get_meeting_by_session(session_uid=session_uid)
    if row is None:
        return None
    return {
        "session_uid": row.get("latest_session_uid"),
        "meeting_id": row.get("id"),
        "status": row.get("status"),
        "end_time": row.get("end_time"),
        "updated_at": row.get("updated_at"),
        "data": row.get("data"),
    }


def is_newest(latest: Optional[dict], *, session_uid: str, meeting_id: int) -> bool:
    """Whether ``latest`` is this session of this meeting."""
    return (
        latest is not None
        and latest.get("session_uid") == session_uid
        and int(latest.get("meeting_id") or 0) == meeting_id
    )


def has_ended(latest: dict) -> bool:
    return latest.get("status") in _TERMINAL


def ended_within(latest: dict, seconds: float, now: datetime) -> bool:
    """Whether the ended meeting ended at most ``seconds`` ago; False when its end cannot be read."""
    ended = _time(latest.get("end_time") or latest.get("updated_at"))
    return ended is not None and (now - ended).total_seconds() <= seconds


def _time(value: Any) -> Optional[datetime]:
    """A row's time, taken as UTC when it names no zone."""
    if not value:
        return None
    if not isinstance(value, datetime):
        try:
            value = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
