"""HotLaunches, the stand-in side."""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from vexa_meeting_api.bots.spawn.fakes.meeting_rows import MeetingTable
from vexa_meeting_api.bots.spawn.hot_launches import hot_launches


class InMemoryHotLaunches:
    """Implements `ports.hot_launches.HotLaunches`."""

    def __init__(self, table: MeetingTable) -> None:
        self._table = table

    async def bot_hot_launches(
        self,
        fingerprint: str,
        *,
        content: Optional[str] = None,
        limit: int,
        since: Optional[datetime] = None,
        until: Optional[datetime] = None,
    ) -> list:
        return hot_launches([{**m, "data": m.get("data") or {}} for m in self._table.meetings.values()], fingerprint,
                            content=content, limit=limit, since=since, until=until)

    async def latest_bot_hot_rollout(self) -> Optional[tuple]:
        used = [(u["rev"], u["sha256"]) for m in self._table.meetings.values()
                if (u := (m.get("data") or {}).get("bot_hot_used"))]
        return max(used, key=lambda u: (u[0], u[1] is not None), default=None)
