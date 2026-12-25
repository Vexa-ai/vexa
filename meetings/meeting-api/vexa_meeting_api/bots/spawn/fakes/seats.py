"""Seats, the stand-in side. No await between check and insert, so the same race closes without a database."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from vexa_meeting_api.bots.spawn.errors import (
    DuplicateMeeting, MaxBotsExceeded, MeetingStopped, RoomStillLeaving, stopped_reopen_detail,
)
from vexa_meeting_api.bots.spawn.fakes.meeting_rows import MeetingTable
from vexa_meeting_api.bots.spawn.hot_launches import (
    archive_completion, archive_hot_launch, claim_earlier_run, mark_trail, merge_data, newest_used,
)
from vexa_meeting_api.bots.spawn.planned_claim import claimed_plan_data
from vexa_meeting_api.bots.spawn.ports.meeting_rows import ENDED_BY_START, WORKLOAD_LEFT
from vexa_meeting_api.bots.spawn.ports.seats import SEAT_STATUSES
from vexa_meeting_api.bots.spawn.stop_timing import STOP_REQUESTED_AT


def count_seats(table, user_id, exclude_meeting_id=None) -> int:
    return sum(
        1 for m in table.meetings.values()
        if m["user_id"] == user_id
        and m["status"] in SEAT_STATUSES
        and not table.is_stale_requested(m)
        and m["platform"] != "browser_session"   # infra excluded (parent meetings.py:1091)
        and m["id"] != exclude_meeting_id
    )


def require_free_seat(table, user_id, max_concurrent, exclude_meeting_id=None) -> None:
    """Mirror of the SQL adapter's: no ``await``, so no other start runs between it and the write."""
    if max_concurrent is None:
        return
    if max_concurrent <= 0 or count_seats(table, user_id, exclude_meeting_id) >= max_concurrent:
        raise MaxBotsExceeded(user_id, max_concurrent)


def end_stale_in_room(table, user_id, platform, native_meeting_id) -> list:
    """Mirror of the SQL adapter's."""
    rows = [m for m in table.meetings.values()
            if (m["user_id"], m["platform"], m["native_meeting_id"]) == (
                user_id, platform, native_meeting_id) and table.is_stale_requested(m)]
    for m in rows:
        m["status"] = "failed"
        m["data"].update({
            "stop_requested": True, STOP_REQUESTED_AT: datetime.now(timezone.utc).isoformat(),
            "failure_stage": "requested", "failure_reason": ENDED_BY_START, "completion_reason": "stopped",
            **({WORKLOAD_LEFT: m["bot_container_id"]} if m.get("bot_container_id") else {})})
    return [{**m, "data": dict(m["data"])} for m in rows]


class InMemorySeats:
    """Implements `ports.seats.Seats`."""

    def __init__(self, table: MeetingTable) -> None:
        self._table = table

    async def create_meeting_guarded(
        self,
        *,
        user_id: int,
        platform: str,
        native_meeting_id: str,
        data: dict,
        max_concurrent: Optional[int] = None,
        exclude_meeting_id: Optional[int] = None,
        session_uid: Optional[str] = None,
        claimed_at: Optional[str] = None,
        preserve_planned_schedule_until: Optional[str] = None,
    ) -> dict:
        """ATOMIC dedup + cap + insert (ROB1/ROB2). The check and the insert run with NO ``await``
        between them, so even ``SlowRepo`` (which adds ``await asyncio.sleep(0)`` inside the SEPARATE
        ``count_active_bots`` / ``create_meeting`` methods) cannot interleave concurrent spawns here —
        modelling the real adapter's single-transaction guard (advisory lock + unique partial index)."""
        # 0. depleted — a cap <= 0 means NO bots allowed (0 is "depleted", never "unlimited");
        #    only ``None`` (no cap provided) skips the gate. Mirrors the real adapter.
        if max_concurrent is not None and max_concurrent <= 0:
            raise MaxBotsExceeded(user_id, max_concurrent)
        # 1. dedup — an ACTIVE row for (user, platform, native) blocks the spawn (409).
        for m in self._table.meetings.values():
            if (
                m["user_id"] == user_id
                and m["platform"] == platform
                and m["native_meeting_id"] == native_meeting_id
                and m["status"] in SEAT_STATUSES
                and not self._table.is_stale_requested(m)
            ):
                raise DuplicateMeeting(
                    f"An active meeting already exists for {platform}/{native_meeting_id}"
                )
        if any(m["user_id"] == user_id and m["platform"] == platform
               and m["native_meeting_id"] == native_meeting_id and m["status"] == "stopping"
               for m in self._table.meetings.values()):
            raise RoomStillLeaving(platform, native_meeting_id)
        # 2. cap — count the user's ACTIVE bots (browser_session excluded); reject the N+1th (429).
        require_free_seat(self._table, user_id, max_concurrent, exclude_meeting_id)
        ended = end_stale_in_room(self._table, user_id, platform, native_meeting_id)
        # 2b. claim — a PLANNED row (intent status) for the same (user, platform, native) is
        #     UPGRADED in place, mirroring the real adapter: spawn keys merge OVER the planned
        #     data (title / scheduled_at / workspace_id / auto_join / calendar_uid survive).
        planned_rows = [
            m for m in self._table.meetings.values()
            if m["user_id"] == user_id
            and m["platform"] == platform
            and m["native_meeting_id"] == native_meeting_id
            and m["status"] in ("idle", "scheduled")
        ]
        if planned_rows:
            row = max(planned_rows, key=lambda m: m["id"])  # newest, like the real adapter
            self._table.refuse_lossy_claim(row["data"], data)
            row["status"] = "requested"
            row["end_time"] = None
            row["bot_container_id"] = None
            planned = dict(row["data"])
            # A THIS-REQUEST dispatch supersedes an earlier stop ON THE PLAN. Legacy zombie rows
            # exist (a scheduled row flagged by a rev-193 DELETE that never terminalized it), and
            # claiming one while the flag rides along would make the spawn fence abort the very bot
            # the user just asked for. The flag records intent about the run that WAS planned; this
            # is a new one. (Post-fix, a stop terminalizes the planned row, so it is not claimable
            # at all — this only ever meets rows written by an older build.)
            planned.pop("stop_requested", None)
            planned.pop(STOP_REQUESTED_AT, None)
            claim_earlier_run(planned)
            row["data"] = mark_trail(claimed_plan_data(
                planned, {**dict(data or {}), **newest_used(planned, data)},
                claimed_at=claimed_at, preserve_schedule_until=preserve_planned_schedule_until))
            self._table.add_session(row["id"], session_uid)
            return {**row, "ended_stale": ended}
        # 3. insert — NO await before this point since the dedup read, so the check+insert is atomic.
        row = self._table.insert(user_id=user_id, platform=platform, native_meeting_id=native_meeting_id,
                                 status="requested", data=data)
        self._table.add_session(row["id"], session_uid)
        return {**row, "ended_stale": ended}

    async def reopen_meeting(
        self,
        *,
        meeting_id: int,
        user_id: int,
        max_concurrent: Optional[int] = None,
        data_patch: Optional[dict] = None,
        session_uid: Optional[str] = None,
    ) -> dict:
        from vexa_meeting_api.outputs.transcripts.ports import takes_no_more_words   # transcripts imports this package

        require_free_seat(self._table, user_id, max_concurrent, meeting_id)
        row = self._table.meetings.get(meeting_id)
        if row is None:
            raise DuplicateMeeting("The meeting to continue no longer exists")
        data = row.get("data") or {}
        if data.get("stop_requested"):
            raise MeetingStopped(stopped_reopen_detail(meeting_id))
        closed = takes_no_more_words(data) or any(
            r.get("deletion_pending") for r in (data.get("recordings") or [])
            if isinstance(r, dict)
        )
        if row.get("status") not in ("completed", "failed") or closed:
            raise DuplicateMeeting("Terminal meeting is no longer reusable")
        ended = end_stale_in_room(self._table, user_id, row["platform"], row["native_meeting_id"])
        archive_hot_launch(row["data"], row["status"])
        row["status"] = "requested"
        row["end_time"] = None
        row["bot_container_id"] = None
        # KEEP the row + its transcripts/recordings, and keep the prior run's ENDING too — archived,
        # not erased (the SAME helper the SQL adapter uses).
        archive_completion(row["data"])
        mark_trail(merge_data(row["data"], data_patch))
        self._table.reopened.append(meeting_id)
        self._table.add_session(meeting_id, session_uid)
        return {**row, "ended_stale": ended}

    async def count_active_bots(self, *, user_id: int, exclude_meeting_id: Optional[int] = None) -> int:
        return count_seats(self._table, user_id, exclude_meeting_id)
