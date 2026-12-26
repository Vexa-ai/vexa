"""The revision floor: a document older than one already used, or another one under a used revision,
is refused. The floor only rises, also across a restart when the consumer stores what was used."""
from __future__ import annotations

from typing import Awaitable, Callable, Optional

from vexa_meeting_api.bots.hot.signed.errors import ANOTHER_DOCUMENT, OLDER_REVISION, Refused


class RevisionFloor:
    def __init__(self, last_used: Optional[Callable[[], Awaitable[Optional[tuple]]]] = None) -> None:
        self._last_used = last_used
        #: (rev, sha256 or None) of the newest document used, (-1, None) for none; None until ``load``
        self.newest: Optional[tuple] = None

    @property
    def any_used(self) -> bool:
        """Whether some document has been used, by this process or before its start."""
        return self.newest is not None and self.newest[0] >= 0

    async def load(self) -> None:
        """Reads the stored pair once, at the first document. A read left behind may come late, after a
        newer one: the floor is only raised."""
        if self.newest is not None:
            return
        rev, sha256 = (await self._last_used() if self._last_used is not None else None) or (-1, None)
        if self.newest is None or rev > self.newest[0]:
            self.newest = (rev, sha256)

    def admit(self, rev: int, sha256: str) -> None:
        """Raises Refused for an older revision, or for other bytes under the revision in use."""
        self._refuse_older(rev, sha256)
        used_rev, used = self.newest
        if rev == used_rev and used is not None and sha256 != used:
            raise Refused(ANOTHER_DOCUMENT, f"{used_rev}, sha256 {sha256}, {used} was used", (rev, sha256))

    def raise_to(self, rev: int, sha256: str) -> bool:
        """This document is now in use; Refused when a newer one came meanwhile. True when its revision was
        used before with no hash stored, so its contents could not be compared."""
        self._refuse_older(rev, sha256)
        not_compared = self.newest == (rev, None)
        self.newest = (rev, sha256)
        return not_compared

    def _refuse_older(self, rev: int, sha256: str) -> None:
        if rev < self.newest[0]:
            raise Refused(OLDER_REVISION, f"{rev}, {self.newest[0]} was already used", (rev, sha256))
