"""Ports of the transcribe module: the typing.Protocol seams the service flow composes."""
from __future__ import annotations

from typing import AsyncIterator, Awaitable, Callable, Optional, Protocol


class SttTranscriber(Protocol):
    """One audio buffer in, one parsed verbose_json dict out; typed TranscribeFault on failure."""

    async def transcribe(self, audio: bytes, *, language: Optional[str] = None) -> dict: ...


#: Resolve a meeting's finalized master audio to raw bytes (None: nothing to transcribe).
MasterResolver = Callable[[int], Awaitable[Optional[bytes]]]
#: Every recording of a meeting in order, as (seconds after the first one started, the epoch second the
#: first one started by the bot's own clock or None when it did not say, master audio).
EveryMaster = Callable[[int], AsyncIterator["tuple[float, Optional[float], bytes]"]]


class Versions(Protocol):
    """Where the replaced transcript of a meeting is kept (``previous.PreviousTranscripts``)."""

    async def keep(self, user_id: int, meeting_id: int, version: str, rows: list,
                   clock: Optional[float]) -> None: ...

    async def read(self, user_id: int, meeting_id: int, version: str) -> "tuple[list, Optional[float]]": ...

    async def drop(self, user_id: int, meeting_id: int, *, version: Optional[str] = None,
                   but: Optional[str] = None) -> None: ...
