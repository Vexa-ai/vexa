"""What earlier meetings teach a new start."""
from __future__ import annotations

from datetime import datetime
from typing import Protocol, runtime_checkable


@runtime_checkable
class PastMeetings(Protocol):
    async def room_history(self, platform: str, native_meeting_id: str, since: datetime) -> list:
        """Every account's meetings of one room since `since`, newest first, at most room_memory.HISTORY_LIMIT."""
        ...

    async def recent_transcript_languages(self, user_id: int, meetings: int = 10) -> dict:
        """`{language: segment count}` over this person's last completed meetings."""
        ...
