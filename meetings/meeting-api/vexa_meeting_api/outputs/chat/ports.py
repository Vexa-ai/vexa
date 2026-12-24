"""What chat needs from outside: the caller's running meeting rows. The command bus port is
`CommandPublisher` of `bots/lifecycle/stop`."""
from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class ChatRows(Protocol):
    """The meeting store of `bots/spawn` satisfies it."""

    async def find_active_rows(self, user_id: int, platform: str,
                               native_meeting_id: str) -> list[dict]:
        """Every row of the user for the room that has not ended, newest first."""
        ...
