"""The rows each background sweep looks at."""
from __future__ import annotations

from typing import Optional, Protocol, runtime_checkable


@runtime_checkable
class SweepListings(Protocol):
    async def list_stale_stopping(self, *, older_than_seconds: float) -> list[tuple[int, str, Optional[str]]]:
        """`(meeting_id, session_uid, bot_container_id)` of meetings in `stopping` longer than this."""
        ...

    async def list_stale_nonterminal(
        self,
        *,
        stop_grace: float,
        active_grace: float,
        preactive_grace: Optional[float] = None,
    ) -> list[tuple[int, str, str, Optional[str], bool]]:
        """`(meeting_id, status, session_uid, bot_container_id, stop_requested)` of open rows quiet past the grace
        of their status (stop_timing). For a bot in the meeting, quiet is a candidate only: the sweep asks the runtime."""
        ...

    async def list_unstarted(self) -> list[tuple[int, Optional[str]]]:
        """`(meeting_id, bot_container_id)` of stale requested rows, which have no session to be listed by."""
        ...

    async def list_workloads_left(self) -> list[tuple[int, str]]:
        """`(meeting_id, workload)` of every row marked WORKLOAD_LEFT."""
        ...

    async def list_scheduled_meetings(self) -> list[dict]:
        """Every `scheduled` row with a joinable link; which are due is the auto-join sweep's reading."""
        ...

    async def list_live_meetings(self) -> list[dict]:
        """Every row a bot currently owns, with a joinable link: is someone already in this room?"""
        ...

    async def list_waiting_for_admission(self) -> list[dict]:
        """`{id, trail, told_again}` of every bot in a waiting room whose meeting has a webhook address."""
        ...

    async def list_meet_respawns(self) -> list:
        """`[{id, block}]` of Google Meet meetings on their way in that carry a respawn block."""
        ...
