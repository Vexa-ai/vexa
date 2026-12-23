"""A start over its account's ceiling waits as a `queued` row."""
from __future__ import annotations

from datetime import datetime
from typing import Optional, Protocol, runtime_checkable


@runtime_checkable
class AdmissionQueue(Protocol):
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
        """Write the request as a `queued` row under the account lock, with a start's dedup. No session, no seat.
        A planned row for the room moves to `queued` instead of a second row being written."""
        ...

    async def admit_queued(
        self,
        *,
        meeting_id: int,
        user_id: int,
        max_concurrent: Optional[int] = None,
        data_patch: Optional[dict] = None,
        session_uid: Optional[str] = None,
    ) -> dict:
        """Move a queued row to `requested` if its account has a free seat. MaxBotsExceeded leaves it queued;
        a row no longer queued raises DuplicateMeeting, a stopped one MeetingStopped."""
        ...

    async def list_queued_heads(self, *, limit: int = 2000) -> list:
        """Each account's oldest queued row, oldest first: one per account, so no long queue starves another."""
        ...

    async def list_expired_queued(self, *, before: str, limit: int = 2000) -> list:
        """Queued rows whose deadline is at or before `before`, in any account and position."""
        ...

    async def count_queued(self) -> int:
        """How many requests wait, across all accounts."""
        ...

    async def admission_queue_view(self, *, user_id: int, since: datetime) -> dict:
        """The account's queued row ids in admit order, and when its requests admitted since `since` left the queue."""
        ...
