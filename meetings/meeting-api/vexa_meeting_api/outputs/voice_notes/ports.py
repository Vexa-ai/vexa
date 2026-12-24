"""What the module needs from outside: somewhere to put a note's audio, and the caller's live note."""
from __future__ import annotations

from typing import Optional, Protocol, runtime_checkable


@runtime_checkable
class AudioStreamWriter(Protocol):
    """Append frames and the end marker to a note's stream, and count its samples."""

    async def append(self, stream: str, frame: bytes, *, ttl_sec: int) -> None: ...

    async def end(self, stream: str, *, ttl_sec: int) -> None: ...

    async def alive(self, stream: str, *, ttl_sec: int) -> None:
        """A keepalive entry: the person is still there, so the bot's idle timer resets."""
        ...

    async def add_samples(self, stream: str, samples: int, *, ttl_sec: int) -> int:
        """Add to the note's running sample count and return the new total."""
        ...

    async def samples(self, stream: str) -> int: ...

    async def drop(self, stream: str) -> None:
        """Remove the note's stream and its sample count."""
        ...


class LiveVoiceNotes(Protocol):
    """The one read the socket needs of the meetings table."""

    async def find_active(self, user_id: int, platform: str, native_meeting_id: str) -> Optional[dict]:
        """The caller's own meeting by that id that has not ended, or None."""
        ...
