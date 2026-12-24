"""A meeting's status as its bot's session reads and moves it."""
from __future__ import annotations

from typing import Optional, Protocol, runtime_checkable


@runtime_checkable
class StatusBySession(Protocol):
    async def get_status_by_session(self, *, session_uid: str) -> Optional[str]:
        """The meeting's stored status, or None for an unknown session."""
        ...

    async def get_lifecycle_state_by_session(self, *, session_uid: str) -> Optional[dict]:
        """`{status, data, user_id}`: what the status machine needs to go on after a restart, trail included."""
        ...

    async def update_meeting_status(
        self,
        *,
        session_uid: str,
        status: str,
        completion_reason: Optional[str] = None,
        failure_stage: Optional[str] = None,
        data: Optional[dict] = None,
        only_from: Optional[str] = None,
    ) -> Optional[dict]:
        """Store one lifecycle.v1 advance and return the row; None for an unknown session.
        `only_from`: write nothing unless the row still has that status, under its lock."""
        ...
