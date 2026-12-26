"""Each launch, respawn and continued run of a meeting is one session."""
from __future__ import annotations

from typing import Optional, Protocol, runtime_checkable


@runtime_checkable
class Sessions(Protocol):
    async def create_session(self, *, meeting_id: int, session_uid: str) -> None:
        """Create the session before the bot reports, so its first upload already resolves to its meeting."""
        ...

    async def list_sessions(self, *, meeting_id: int) -> list:
        """The meeting's session uids, oldest first."""
        ...

    async def is_newest_session(self, *, session_uid: str) -> Optional[bool]:
        """Whether this is its meeting's newest session; None for a session no meeting has.
        A report from an older one is not the meeting's any more."""
        ...

    async def get_meeting_by_session(self, *, session_uid: str) -> Optional[dict]:
        """The meeting a session belongs to, with `latest_session_uid`."""
        ...

    async def list_running_sessions(self) -> list[tuple[str, int]]:
        """``(session_uid, meeting_id)`` of the newest session of each meeting a bot runs
        (``BOT_RUNNING_STATUSES``)."""
        ...
