"""Sessions, the stand-in side."""
from __future__ import annotations

from typing import Optional

from vexa_meeting_api.bots.spawn.fakes.meeting_rows import MeetingTable
from vexa_meeting_api.meeting.tables.statuses import BOT_RUNNING_STATUSES


class InMemorySessions:
    """Implements `ports.sessions.Sessions`."""

    def __init__(self, table: MeetingTable) -> None:
        self._table = table

    async def create_session(self, *, meeting_id: int, session_uid: str) -> None:
        self._table.sessions.append({"meeting_id": meeting_id, "session_uid": session_uid})

    async def list_sessions(self, *, meeting_id: int) -> list:
        return [s["session_uid"] for s in self._table.sessions if s["meeting_id"] == meeting_id]

    async def list_running_sessions(self) -> list[tuple[str, int]]:
        newest = {s["meeting_id"]: s["session_uid"] for s in self._table.sessions}
        return [(uid, mid) for mid, uid in newest.items()
                if (self._table.meetings.get(mid) or {}).get("status") in BOT_RUNNING_STATUSES]

    async def is_newest_session(self, *, session_uid: str) -> Optional[bool]:
        sess = next((s for s in self._table.sessions if s["session_uid"] == session_uid), None)
        if sess is None:
            return None
        return [s for s in self._table.sessions if s["meeting_id"] == sess["meeting_id"]][-1] is sess

    async def get_meeting_by_session(self, *, session_uid: str) -> Optional[dict]:
        sess = next((s for s in self._table.sessions if s["session_uid"] == session_uid), None)
        if sess is None:
            return None
        row = self._table.meetings.get(sess["meeting_id"])
        if row is None:
            return None
        latest = next(
            (s["session_uid"] for s in reversed(self._table.sessions) if s["meeting_id"] == row["id"]), None
        )
        return {**dict(row), "data": dict(row.get("data") or {}), "latest_session_uid": latest}
