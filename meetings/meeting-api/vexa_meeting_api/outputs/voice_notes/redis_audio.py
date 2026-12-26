"""`AudioStreamWriter` over meeting-api's own Redis connection. The stream is capped by length as
a backstop (the sample count is the real cap), and both keys expire on their own."""
from __future__ import annotations

from vexa_meeting_api.outputs.voice_notes.audio_stream import FIELD_ALIVE, FIELD_END, FIELD_FRAME, sample_count_key

#: The stream's length backstop, in entries.
STREAM_MAXLEN = 200_000


class RedisAudioStreamWriter:
    def __init__(self, client) -> None:
        self._r = client

    async def append(self, stream: str, frame: bytes, *, ttl_sec: int) -> None:
        await self._r.xadd(stream, {FIELD_FRAME: bytes(frame)}, maxlen=STREAM_MAXLEN, approximate=True)
        await self._r.expire(stream, ttl_sec)

    async def end(self, stream: str, *, ttl_sec: int) -> None:
        await self._r.xadd(stream, {FIELD_END: "1"})
        await self._r.expire(stream, ttl_sec)

    async def alive(self, stream: str, *, ttl_sec: int) -> None:
        await self._r.xadd(stream, {FIELD_ALIVE: "1"}, maxlen=STREAM_MAXLEN, approximate=True)
        await self._r.expire(stream, ttl_sec)

    async def add_samples(self, stream: str, samples: int, *, ttl_sec: int) -> int:
        key = sample_count_key(stream)
        total = int(await self._r.incrby(key, samples))
        await self._r.expire(key, ttl_sec)
        return total

    async def samples(self, stream: str) -> int:
        raw = await self._r.get(sample_count_key(stream))
        return int(raw or 0)

    async def drop(self, stream: str) -> None:
        await self._r.delete(stream, sample_count_key(stream))
