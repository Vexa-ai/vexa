"""One recording stretch on the voice-note socket: say ready, take audio at a bounded pace, report
progress, and end the note on Stop or at its longest duration. A dropped socket may reconnect and
continue: the note's sample count lives in Redis, not on the socket.

The frames each side sends, and the refusals, are in the README.
"""
from __future__ import annotations

import json
from typing import Awaitable, Callable, Optional

from fastapi import WebSocket, WebSocketDisconnect

from vexa_meeting_api.bots.spawn.workload_redis import voice_note_stream
from vexa_meeting_api.outputs.voice_notes import limits
from vexa_meeting_api.outputs.voice_notes.audio_frame import SAMPLE_RATE, frame_samples
from vexa_meeting_api.outputs.voice_notes.audio_stream import PLATFORM
from vexa_meeting_api.outputs.voice_notes.errors import (
    BadFrame,
    CapReached,
    NoteNotFound,
    RateLimited,
    VoiceNoteRefused,
)
from vexa_meeting_api.outputs.voice_notes.ports import AudioStreamWriter, LiveVoiceNotes


async def serve_recording(ws: WebSocket, native_meeting_id: str, notes: LiveVoiceNotes,
                          writer: AudioStreamWriter, *, clock: Callable[[], float],
                          sleep: Callable[[float], Awaitable[None]]) -> None:
    """Serve the socket until Stop, a refusal, or the browser goes away."""
    try:
        recording = await _open(ws, native_meeting_id, notes, writer, clock, sleep)
        await recording.take_until_stop()
    except VoiceNoteRefused as refusal:
        await _refuse(ws, refusal)


async def _open(ws: WebSocket, native_meeting_id: str, notes: LiveVoiceNotes,
                writer: AudioStreamWriter, clock: Callable[[], float],
                sleep: Callable[[float], Awaitable[None]]) -> "_Recording":
    """Accept the socket and say `ready`: the caller's own live voice note by that id, continuing
    from the samples already received. The cap is the note's own
    (`data.voice_note.max_duration_sec`), else the deployment's. Raises `NoteNotFound`."""
    user_id = _caller(ws)
    note = None if user_id is None else await notes.find_active(user_id, PLATFORM, native_meeting_id)
    if note is None:
        await ws.accept()
        raise NoteNotFound()
    cap_sec = int(((note.get("data") or {}).get("voice_note") or {}).get("max_duration_sec")
                  or limits.max_duration_sec())
    stream = voice_note_stream(note["id"])
    ttl = limits.stream_ttl_sec()
    await ws.accept()
    received = await writer.samples(stream)
    await _send(ws, type="ready", max_duration_sec=cap_sec, received_sec=_seconds(received))
    return _Recording(ws, writer, stream=stream, ttl=ttl, cap_sec=cap_sec, received=received,
                      clock=clock, sleep=sleep)


def _caller(ws: WebSocket) -> Optional[int]:
    """The person the gateway signed for (`x-user-id`, verified by the identity guard)."""
    raw = ws.headers.get("x-user-id")
    try:
        return int(raw) if raw else None
    except ValueError:
        return None


class _Recording:
    """One socket: the note's stream, its cap, the samples received, the pace."""

    def __init__(self, ws: WebSocket, writer: AudioStreamWriter, *, stream: str, ttl: int,
                 cap_sec: int, received: int, clock: Callable[[], float],
                 sleep: Callable[[float], Awaitable[None]]) -> None:
        self.ws, self.writer, self.stream, self.ttl = ws, writer, stream, ttl
        self.cap_samples = cap_sec * SAMPLE_RATE
        self.received = self.reported = received
        self.clock, self.sleep = clock, sleep
        self.opened = clock()
        self.taken = 0                     # samples this socket took (the pace is per socket)
        self.last_alive: Optional[float] = None
        self.text_budget = _TextBudget(limits.TEXT_FRAME_BURST, limits.TEXT_FRAMES_PER_SEC, self.opened)

    async def take_until_stop(self) -> None:
        """Every frame until Stop or until the browser goes away. Raises a `VoiceNoteRefused`."""
        try:
            while True:
                message = await self.ws.receive()
                if message.get("type") == "websocket.disconnect":
                    return
                if message.get("bytes") is not None:
                    await self._take_audio(message["bytes"])
                elif await self._take_command(message.get("text")):
                    return
        except WebSocketDisconnect:
            return

    async def _take_audio(self, frame: bytes) -> None:
        """Check the frame, hold it to the pace, append it, count it, report progress about once a
        second of audio. Raises `BadFrame`, and `CapReached` after appending the end marker."""
        samples = frame_samples(frame)
        if samples is None:
            raise BadFrame()
        if self.received + samples > self.cap_samples:
            await self.writer.end(self.stream, ttl_sec=limits.END_TTL_SEC)
            raise CapReached()
        await self._wait_for_pace(samples)
        await self.writer.append(self.stream, frame, ttl_sec=self.ttl)
        self.received = await self.writer.add_samples(self.stream, samples, ttl_sec=self.ttl)
        if self.received - self.reported >= SAMPLE_RATE:
            self.reported = self.received
            await _send(self.ws, type="progress", received_sec=_seconds(self.received))

    async def _wait_for_pace(self, samples: int) -> None:
        """Sleep until the wall clock allows this frame: no faster than `PACE_FACTOR` times
        realtime past a burst of `PACE_BURST_SEC`."""
        self.taken += samples
        due = self.opened + (self.taken / SAMPLE_RATE - limits.PACE_BURST_SEC) / limits.PACE_FACTOR
        wait = due - self.clock()
        if wait > 0:
            await self.sleep(wait)

    async def _take_command(self, text: Optional[str]) -> bool:
        """True once the note is stopped. `stop` appends the end marker, answers `stopped` and closes
        1000; `ping` writes a keepalive at most once per `ALIVE_MIN_INTERVAL_SEC` and answers `pong`;
        anything else is answered `unknown_message`. Raises `RateLimited` past the text budget."""
        now = self.clock()
        if not self.text_budget.take(now):
            raise RateLimited()
        try:
            command = json.loads(text) if text else None
        except ValueError:
            command = None
        kind = command.get("type") if isinstance(command, dict) else None
        if kind == "stop":
            await self.writer.end(self.stream, ttl_sec=limits.END_TTL_SEC)
            await _send(self.ws, type="stopped", received_sec=_seconds(self.received))
            await self.ws.close(code=1000)
            return True
        if kind == "ping":
            if self.last_alive is None or now - self.last_alive >= limits.ALIVE_MIN_INTERVAL_SEC:
                self.last_alive = now
                await self.writer.alive(self.stream, ttl_sec=self.ttl)
            await _send(self.ws, type="pong")
        else:
            await _send(self.ws, type="error", error="unknown_message")
        return False


async def _refuse(ws: WebSocket, refusal: VoiceNoteRefused) -> None:
    """Send `{"type": "error", "error": <word>}`, then close with the refusal's code."""
    try:
        await _send(ws, type="error", error=refusal.error)
    except Exception:  # noqa: BLE001 — the close below is the refusal
        pass
    try:
        await ws.close(code=refusal.code)
    except WebSocketDisconnect:
        pass


async def _send(ws: WebSocket, **message) -> None:
    await ws.send_text(json.dumps(message))


def _seconds(samples: int) -> float:
    return round(samples / SAMPLE_RATE, 2)


class _TextBudget:
    """Text frames share a token bucket: `TEXT_FRAME_BURST`, refilled `TEXT_FRAMES_PER_SEC`."""

    def __init__(self, capacity: float, refill_per_sec: float, now: float) -> None:
        self.capacity, self.refill, self.tokens, self.last = capacity, refill_per_sec, capacity, now

    def take(self, now: float) -> bool:
        self.tokens = min(self.capacity, self.tokens + (now - self.last) * self.refill)
        self.last = now
        if self.tokens >= 1:
            self.tokens -= 1
            return True
        return False
