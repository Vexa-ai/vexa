"""The audio stream in memory, so the socket runs with no Redis."""
from __future__ import annotations

from vexa_meeting_api.outputs.voice_notes.audio_stream import FIELD_ALIVE, FIELD_END, FIELD_FRAME


class InMemoryAudioStreamWriter:
    def __init__(self) -> None:
        self.entries: dict[str, list[dict]] = {}
        self.counts: dict[str, int] = {}
        #: The last expiry each stream was given, in seconds.
        self.ttls: dict[str, int] = {}

    async def append(self, stream: str, frame: bytes, *, ttl_sec: int) -> None:
        self.entries.setdefault(stream, []).append({FIELD_FRAME: bytes(frame)})
        self.ttls[stream] = ttl_sec

    async def end(self, stream: str, *, ttl_sec: int) -> None:
        self.entries.setdefault(stream, []).append({FIELD_END: "1"})
        self.ttls[stream] = ttl_sec

    async def alive(self, stream: str, *, ttl_sec: int) -> None:
        self.entries.setdefault(stream, []).append({FIELD_ALIVE: "1"})
        self.ttls[stream] = ttl_sec

    async def add_samples(self, stream: str, samples: int, *, ttl_sec: int) -> int:
        self.counts[stream] = self.counts.get(stream, 0) + samples
        return self.counts[stream]

    async def samples(self, stream: str) -> int:
        return self.counts.get(stream, 0)

    async def drop(self, stream: str) -> None:
        self.entries.pop(stream, None)
        self.counts.pop(stream, None)
        self.ttls.pop(stream, None)
