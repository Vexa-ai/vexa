"""StatusBySession, the stand-in side."""
from __future__ import annotations

from typing import Callable, Optional

from vexa_meeting_api.bots.spawn.fakes.meeting_rows import MeetingTable
from vexa_meeting_api.bots.spawn.run_facts import with_run_facts


class InMemoryStatusBySession:
    """Implements `ports.status_by_session.StatusBySession`."""

    def __init__(self, table: MeetingTable) -> None:
        self._table = table

    async def get_status_by_session(self, *, session_uid: str) -> Optional[str]:
        sess = next((s for s in self._table.sessions if s["session_uid"] == session_uid), None)
        if sess is None:
            return None
        row = self._table.meetings.get(sess["meeting_id"])
        return row["status"] if row else None

    async def get_lifecycle_state_by_session(self, *, session_uid: str) -> Optional[dict]:
        sess = next((s for s in self._table.sessions if s["session_uid"] == session_uid), None)
        if sess is None:
            return None
        row = self._table.meetings.get(sess["meeting_id"])
        if row is None:
            return None
        return {
            "status": row["status"],
            "data": dict(row.get("data") or {}),
            "user_id": row.get("user_id"),
        }

    async def update_meeting_status(
        self,
        *,
        session_uid: str,
        status: str,
        completion_reason: Optional[str] = None,
        failure_stage: Optional[str] = None,
        data: Optional[dict] = None,
        only_from: Optional[str] = None,
        only_over: Optional[Callable[[Optional[str]], bool]] = None,
    ) -> Optional[dict]:
        sess = next((s for s in self._table.sessions if s["session_uid"] == session_uid), None)
        if sess is None:
            return  # unknown session — no-op (mirrors the SQL adapter)
        row = self._table.meetings.get(sess["meeting_id"])
        if row is None or (only_from is not None and row["status"] != only_from):
            return
        if only_over is not None and not only_over(row["status"]):
            return
        row["status"] = status
        if completion_reason is not None:
            row["data"]["completion_reason"] = completion_reason
        if failure_stage is not None:
            row["data"]["failure_stage"] = failure_stage
        row["data"] = with_run_facts(row["data"], data)
        return dict(row)
