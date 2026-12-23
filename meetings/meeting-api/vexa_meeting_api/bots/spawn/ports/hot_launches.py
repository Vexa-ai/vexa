"""What launches ran, read back for bot_hot's automatic stop."""
from __future__ import annotations

from datetime import datetime
from typing import Optional, Protocol, runtime_checkable


@runtime_checkable
class HotLaunches(Protocol):
    async def bot_hot_launches(
        self,
        fingerprint: str,
        *,
        content: Optional[str] = None,
        limit: int,
        since: Optional[datetime] = None,
        until: Optional[datetime] = None,
    ) -> list:
        """Any account's launches given this hot run, or with `content` any run of that content, newest first,
        in the shape `spawn.hot_launches.hot_launches` answers. `since` is never earlier than HOT_LAUNCHES_WINDOW ago."""
        ...

    async def latest_bot_hot_rollout(self) -> Optional[tuple]:
        """`(rev, sha256)` of the newest rollout any launch was made by, or None. An older rollout is refused against it."""
        ...
