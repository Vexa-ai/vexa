"""What hot bots need from outside: a source of hot files, and the launches the database remembers."""
from __future__ import annotations

from datetime import datetime
from typing import Optional, Protocol


class HotSource(Protocol):
    """A deployment's storage. It only fetches bytes and makes links: everything it returns is checked here."""

    def read(self, key: str) -> Optional[bytes]:
        """The object's bytes, or None when there is no such object. May raise on a failed read."""
        ...

    def link(self, key: str) -> str:
        """A URL a bot downloads this object from."""
        ...


class LaunchHistory(Protocol):
    """The launches on the meeting rows, as the automatic stop and a restart read them."""

    async def bot_hot_launches(self, fingerprint: str, *, content: str, limit: int,
                               since: Optional[datetime] = None, until: Optional[datetime] = None) -> list[dict]:
        """The newest launches of a content under any name, newest first; those recorded before the
        content was written match by fingerprint."""
        ...

    async def latest_bot_hot_rollout(self) -> Optional[tuple]:
        """(rev, sha256) of the newest rollout any launch used, or None."""
        ...
