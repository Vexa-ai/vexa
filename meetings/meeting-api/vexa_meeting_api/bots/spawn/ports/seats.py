"""A start takes one of its account's seats, counted and written in one transaction."""
from __future__ import annotations

from typing import Optional, Protocol, runtime_checkable

#: The statuses in which a bot holds one of its account's seats. `needs_help` is one: that bot's
#: workload is running and waits for a person. Both sides of this port count with this tuple.
SEAT_STATUSES = ("requested", "joining", "awaiting_admission", "needs_help", "active")


@runtime_checkable
class Seats(Protocol):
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
        """Dedup, seat count and insert with nothing able to run between them.
        Raises DuplicateMeeting for a taken room, MaxBotsExceeded for a full account (a cap <= 0 is depleted,
        only None is no cap), StartsBusy when the account's lock is not free in time. A planned row for the room
        is claimed instead of a second row being written; with `claimed_at`, a calendar occurrence later than
        `preserve_planned_schedule_until` gives up its time to this run (planned_claim.py). The answer carries `ended_stale`: the account's own
        stale requested rows this start ended, whose workloads the caller deletes."""
        ...

    async def reopen_meeting(
        self,
        *,
        meeting_id: int,
        user_id: int,
        max_concurrent: Optional[int] = None,
        data_patch: Optional[dict] = None,
        session_uid: Optional[str] = None,
    ) -> dict:
        """Put an ended row back to `requested` for a continued run, keeping its id and its history.
        A continued run is a start: counted under the same lock. A row the user stopped raises MeetingStopped;
        one being deleted, or no longer ended, raises DuplicateMeeting."""
        ...

    async def count_active_bots(self, *, user_id: int, exclude_meeting_id: Optional[int] = None) -> int:
        """How many seats the account holds now; `browser_session` rows hold none."""
        ...
