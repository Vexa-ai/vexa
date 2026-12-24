"""The rows in memory, for tests and for the app made without a database."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable, Optional


class InMemoryReadRows:
    """``ReadRows`` as a list. ``owners`` maps a meeting's id to ``(owner_id, workspace_id)``."""

    def __init__(self, owners: Optional[dict] = None, *,
                 now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> None:
        self.owners, self._now = owners or {}, now
        self.stored: list = []
        self.fails: Optional[Exception] = None

    async def add(self, rows):
        if self.fails is not None:
            raise self.fails
        for row in rows:
            if all(kept["id"] != row["id"] for kept in self.stored):
                owner, workspace = self.owners.get(row["meeting_id"], (None, None))
                self.stored.append({**row, "owner_id": owner, "workspace_id": workspace})

    async def search(self, *, meeting_id=None, person=None, workspace_id=None, since=None, until=None,
                     before=None, limit=100):
        found = [r for r in self.stored
                 if meeting_id in (None, r["meeting_id"])
                 and (person is None or person in (r["reader_id"], r["on_behalf_of"]))
                 and workspace_id in (None, r["workspace_id"])
                 and (since is None or r["read_at"] >= since) and (until is None or r["read_at"] < until)
                 and (before is None or (r["read_at"], r["id"]) < before)]
        return sorted(found, key=lambda r: (r["read_at"], r["id"]), reverse=True)[:limit]

    async def remove_expired(self):
        kept = [r for r in self.stored if r["keep_until"] is None or r["keep_until"] > self._now()]
        gone, self.stored = len(self.stored) - len(kept), kept
        return gone
