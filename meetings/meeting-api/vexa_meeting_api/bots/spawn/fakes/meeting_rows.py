"""MeetingRows, the stand-in side. `MeetingTable` is the state every stand-in of this folder shares."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable, Optional

from vexa_meeting_api.bots.lifecycle.status import dominant_completion_reason
from vexa_meeting_api.bots.lifecycle.meet_respawn.decision import bot_not_heard, retired_workload
from vexa_meeting_api.bots.spawn.hot_launches import merge_data
from vexa_meeting_api.bots.spawn.ports.meeting_rows import both_heard
from vexa_meeting_api.bots.spawn.ports.seats import SEAT_STATUSES
from vexa_meeting_api.bots.spawn.stop_timing import quiet_since
from vexa_meeting_api.meeting.retention.hold import LegalHoldActive, plan_loses
from vexa_meeting_api.meeting.tables.statuses import REQUESTED_STALE_S


class MeetingTable:
    """The meetings and sessions every stand-in of this folder reads and writes: one table, as in
    Postgres, so a row written through one port is seen through another."""

    def __init__(self) -> None:
        self.meetings: dict[int, dict] = {}
        self.next_id = 1
        self.sessions: list[dict] = []    # every session of every meeting, in the order they started
        self.reopened: list[int] = []     # meeting ids a continued run reused
        self.held_workspaces: set[str] = set()      # the workspaces under a legal hold

    def refuse_lossy_claim(self, planned: dict, data: Optional[dict]) -> None:
        """Mirror of ``sql.seats.refuse_lossy_claim``."""
        if planned.get("workspace_id") in self.held_workspaces and plan_loses(planned, dict(data or {})):
            raise LegalHoldActive()

    def insert(self, *, user_id: int, platform: str, native_meeting_id: str, status: str, data: dict) -> dict:
        """A new row with the next id and its times: the row itself, not a copy."""
        row = {
            "id": self.next_id,
            "user_id": user_id,
            "platform": platform,
            "native_meeting_id": native_meeting_id,
            "platform_specific_id": native_meeting_id,
            "status": status,
            "bot_container_id": None,
            "start_time": None,
            "end_time": None,
            "data": dict(data or {}),
            "created_at": "2026-06-20T09:00:00Z",
            "updated_at": "2026-06-20T09:00:00Z",
        }
        self.meetings[self.next_id] = row
        self.next_id += 1
        return row

    def add_session(self, meeting_id: int, session_uid: Optional[str]) -> None:
        """One more session of the meeting; none for a start that names none."""
        if session_uid:
            self.sessions.append({"meeting_id": meeting_id, "session_uid": session_uid})

    def latest_session(self, meeting_id: int) -> Optional[dict]:
        """The meeting's newest session, or None."""
        return next((s for s in reversed(self.sessions) if s["meeting_id"] == meeting_id), None)

    def is_stale_requested(self, m: dict) -> bool:
        """``meeting.tables.stale_requested``: a `requested` row with no session, unchanged for too long."""
        u = quiet_since("requested", m.get("updated_at"), None, 0)
        return (m["status"] == "requested" and u is not None
                and (datetime.now(timezone.utc) - u).total_seconds() > REQUESTED_STALE_S
                and self.latest_session(m["id"]) is None)


class InMemoryMeetingRows:
    """Implements `ports.meeting_rows.MeetingRows`."""

    def __init__(self, table: MeetingTable) -> None:
        self._table = table

    async def find_active(self, user_id: int, platform: str, native_meeting_id: str) -> Optional[dict]:
        for m in self._table.meetings.values():
            if (
                m["user_id"] == user_id
                and m["platform"] == platform
                and m["native_meeting_id"] == native_meeting_id
                and m["status"] in SEAT_STATUSES
            ):
                return dict(m)
        return None

    async def find_active_rows(self, user_id: int, platform: str, native_meeting_id: str) -> list[dict]:
        rows = [
            dict(m) for m in self._table.meetings.values()
            if m["user_id"] == user_id
            and m["platform"] == platform
            and m["native_meeting_id"] == native_meeting_id
            and m["status"] not in ("completed", "failed")
        ]
        rows.sort(key=lambda m: m.get("id") or 0, reverse=True)   # newest first, as the SQL does
        return rows

    async def find_active_rows_bound(
        self,
        platform: str,
        native_meeting_id: str,
        workspace_ids: list[str],
    ) -> list[dict]:
        wanted = set(workspace_ids or [])
        rows = [
            dict(m) for m in self._table.meetings.values()
            if m["platform"] == platform
            and m["native_meeting_id"] == native_meeting_id
            and m["status"] not in ("completed", "failed")
            and (m.get("data") or {}).get("workspace_id") in wanted
        ]
        rows.sort(key=lambda m: m.get("id") or 0, reverse=True)
        return rows

    async def find_latest(self, user_id: int, platform: str, native_meeting_id: str) -> Optional[dict]:
        rows = [
            m for m in self._table.meetings.values()
            if m["user_id"] == user_id
            and m["platform"] == platform
            and m["native_meeting_id"] == native_meeting_id
        ]
        if not rows:
            return None
        return dict(max(rows, key=lambda m: m["id"]))  # id is monotonic → most recent

    async def find_by_container(self, *, bot_container_id: str) -> Optional[dict]:
        row = next(
            (m for m in self._table.meetings.values() if m.get("bot_container_id") == bot_container_id), None
        )
        if row is None:
            return None
        sid = next(
            (s["session_uid"] for s in reversed(self._table.sessions) if s["meeting_id"] == row["id"]), None
        )
        return {
            "meeting_id": row["id"],
            "status": row["status"],
            "session_uid": sid,
            "stop_requested": bool((row.get("data") or {}).get("stop_requested")),
            "respawn_retired": retired_workload(row.get("data") if isinstance(row.get("data"), dict) else {}, bot_container_id),
        }

    async def get_meeting(self, meeting_id: int) -> Optional[dict]:
        row = self._table.meetings.get(meeting_id)
        # A COPY, like every other read: the spawn fence must observe committed row state, never
        # alias the live dict (which would make the fence pass trivially in-process and hide the
        # very race it exists to close).
        return dict(row) if row else None

    async def create_meeting(
        self,
        *,
        user_id: int,
        platform: str,
        native_meeting_id: str,
        data: dict,
    ) -> dict:
        return dict(self._table.insert(user_id=user_id, platform=platform, native_meeting_id=native_meeting_id,
                                       status="requested", data=data))

    async def set_bot_container(self, *, meeting_id: int, bot_container_id: str) -> dict:
        row = self._table.meetings[meeting_id]
        row["bot_container_id"] = bot_container_id
        return dict(row)

    async def note_start(self, *, bot_container_id: str, heard: str) -> Optional[dict]:
        row = next((m for m in self._table.meetings.values() if m.get("bot_container_id") == bot_container_id), None)
        if row is None or not bot_not_heard(row["status"], row["data"]):
            return None
        sid = next((s["session_uid"] for s in reversed(self._table.sessions) if s["meeting_id"] == row["id"]), None)
        return {"meeting_id": row["id"], "session_uid": sid,
                "both": both_heard(row["data"], bot_container_id, heard)}

    async def fail_meeting(
        self,
        *,
        meeting_id: int,
        reason: str,
        failure_stage: Optional[str] = "requested",
        completion_reason: str = "start_failed",
        data: Optional[dict] = None,
        only_if: Optional[Callable[[str, Optional[dict]], bool]] = None,
        unstarted_only: bool = False,
        workload: Optional[str] = None,
    ) -> Optional[dict]:
        row = self._table.meetings.get(meeting_id)
        if row is None or (only_if is not None and not only_if(row["status"], row.get("data"))):
            return None
        if unstarted_only and (row["status"] != "requested" or (row.get("bot_container_id") or None) != workload
                               or (workload and not self._table.is_stale_requested(row))
                               or any(s["meeting_id"] == meeting_id for s in self._table.sessions)):
            return None
        row["status"] = "failed"
        row["data"].update(dict(data or {}))
        if failure_stage is not None:
            row["data"]["failure_stage"] = failure_stage
        row["data"]["failure_reason"] = reason
        row["data"]["completion_reason"] = dominant_completion_reason(
            completion_reason, stop_requested=bool(row["data"].get("stop_requested"))
        )
        return dict(row)

    async def merge_meeting_data(self, meeting_id: int, patch: dict, *, quiet: bool = False,
                                 only_if: Optional[dict] = None) -> bool:
        m = self._table.meetings.get(meeting_id)
        if m is None or any(m["data"].get(key) != value for key, value in (only_if or {}).items()):
            return False
        merge_data(m["data"], patch)
        return True
