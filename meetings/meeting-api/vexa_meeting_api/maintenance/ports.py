"""What the commands need from outside, as Protocols."""
from __future__ import annotations

from typing import Iterable, Protocol


class ErasedMeetings(Protocol):
    """The meetings whose transcript was deleted: rows carrying ``data.artifact_deletion``."""

    async def erased_meeting_ids(self) -> Iterable[int]: ...


class TranscriptKeys(Protocol):
    """The three Redis calls the sweep makes."""

    async def exists(self, *keys: str) -> int: ...

    async def delete(self, *keys: str) -> int: ...

    async def srem(self, name: str, *values: str) -> int: ...
