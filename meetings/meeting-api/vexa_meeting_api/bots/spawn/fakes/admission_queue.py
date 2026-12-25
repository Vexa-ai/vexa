"""AdmissionQueue, the stand-in side."""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from vexa_meeting_api.bots.spawn.errors import (
    DuplicateMeeting, MaxBotsExceeded, MeetingStopped, RoomStillLeaving, stopped_reopen_detail,
)
from vexa_meeting_api.bots.spawn.fakes.meeting_rows import MeetingTable
from vexa_meeting_api.bots.spawn.fakes.seats import end_stale_in_room, require_free_seat
from vexa_meeting_api.bots.spawn.hot_launches import claim_earlier_run, mark_trail, merge_data
from vexa_meeting_api.bots.spawn.planned_claim import claimed_plan_data
from vexa_meeting_api.bots.spawn.ports.seats import SEAT_STATUSES
from vexa_meeting_api.bots.spawn.stop_timing import STOP_REQUESTED_AT


class InMemoryAdmissionQueue:
    """Implements `ports.admission_queue.AdmissionQueue`."""

    def __init__(self, table: MeetingTable) -> None:
        self._table = table

    async def create_meeting_queued(
        self,
        *,
        user_id: int,
        platform: str,
        native_meeting_id: str,
        data: dict,
        max_queued: Optional[int] = None,
        claimed_at: Optional[str] = None,
        preserve_planned_schedule_until: Optional[str] = None,
    ) -> dict:
        """Mirror of the SQL adapter's: dedup against open bots and queued requests, the account's
        queue limit, claim a plan."""
        room = (user_id, platform, native_meeting_id)
        for m in self._table.meetings.values():
            if ((m["user_id"], m["platform"], m["native_meeting_id"]) == room
                    and (m["status"] == "queued"
                         or (m["status"] in SEAT_STATUSES and not self._table.is_stale_requested(m)))):
                raise DuplicateMeeting(
                    f"An active meeting already exists for {platform}/{native_meeting_id}")
        if any((m["user_id"], m["platform"], m["native_meeting_id"]) == room and m["status"] == "stopping"
               for m in self._table.meetings.values()):
            raise RoomStillLeaving(platform, native_meeting_id)
        if max_queued is not None and sum(
                1 for m in self._table.meetings.values()
                if m["user_id"] == user_id and m["status"] == "queued") >= max_queued:
            raise MaxBotsExceeded(user_id, max_queued)
        ended = end_stale_in_room(self._table, user_id, platform, native_meeting_id)
        planned = [m for m in self._table.meetings.values()
                   if (m["user_id"], m["platform"], m["native_meeting_id"]) == room
                   and m["status"] in ("idle", "scheduled")]
        if planned:
            row = max(planned, key=lambda m: m["id"])
            self._table.refuse_lossy_claim(row["data"], data)
            kept = dict(row["data"])
            kept.pop("stop_requested", None)
            kept.pop(STOP_REQUESTED_AT, None)
            claim_earlier_run(kept)
            row.update(status="queued", end_time=None, bot_container_id=None,
                       data=claimed_plan_data(
                           kept, dict(data or {}), claimed_at=claimed_at,
                           preserve_schedule_until=preserve_planned_schedule_until))
            return {**row, "ended_stale": ended}
        row = self._table.insert(user_id=user_id, platform=platform, native_meeting_id=native_meeting_id,
                                 status="queued", data=data)
        return {**row, "ended_stale": ended}

    async def admit_queued(
        self,
        *,
        meeting_id: int,
        user_id: int,
        max_concurrent: Optional[int] = None,
        data_patch: Optional[dict] = None,
        session_uid: Optional[str] = None,
    ) -> dict:
        """Mirror of the SQL adapter's."""
        if max_concurrent is not None and max_concurrent <= 0:
            raise MaxBotsExceeded(user_id, max_concurrent)
        row = self._table.meetings.get(meeting_id)
        if row is None or row["user_id"] != user_id or row["status"] != "queued":
            raise DuplicateMeeting("This request is no longer queued")
        if (row.get("data") or {}).get("stop_requested"):
            raise MeetingStopped(stopped_reopen_detail(meeting_id))
        require_free_seat(self._table, user_id, max_concurrent, meeting_id)
        row["status"] = "requested"
        mark_trail(merge_data(row["data"], data_patch))
        self._table.add_session(meeting_id, session_uid)
        return {**row, "ended_stale": []}

    async def list_queued_heads(self, *, limit: int = 2000) -> list:
        heads: dict = {}
        for m in sorted(self._table.meetings.values(), key=lambda m: m["id"]):
            if m["status"] == "queued":
                heads.setdefault(m["user_id"], m)
        rows = sorted(heads.values(), key=lambda m: m["id"])[:limit]
        return [{**m, "data": dict(m["data"])} for m in rows]

    async def list_expired_queued(self, *, before: str, limit: int = 2000) -> list:
        rows = [m for m in sorted(self._table.meetings.values(), key=lambda m: m["id"])
                if m["status"] == "queued"
                and str(((m.get("data") or {}).get("admission_queue") or {}).get("deadline") or "~") <= before]
        return [{**m, "data": dict(m["data"])} for m in rows[:limit]]

    async def count_queued(self) -> int:
        return sum(1 for m in self._table.meetings.values() if m["status"] == "queued")

    async def admission_queue_view(self, *, user_id: int, since: datetime) -> dict:
        queued = sorted(m["id"] for m in self._table.meetings.values()
                        if m["user_id"] == user_id and m["status"] == "queued")
        admitted = [((m.get("data") or {}).get("admission_queue") or {}).get("admitted_at")
                    for m in self._table.meetings.values() if m["user_id"] == user_id]
        return {"queued": queued, "admitted_at": [a for a in admitted if a]}
