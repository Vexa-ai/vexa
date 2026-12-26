"""The voice-note routes."""
from __future__ import annotations

import asyncio
import time
from typing import Awaitable, Callable

from fastapi import APIRouter, Depends, WebSocket
from fastapi.responses import JSONResponse

from vexa_meeting_api.doors.inbound.regime import require_person
from vexa_meeting_api.outputs.voice_notes.ports import AudioStreamWriter, LiveVoiceNotes
from vexa_meeting_api.outputs.voice_notes.recorder import record_voice_note
from vexa_meeting_api.outputs.voice_notes.recording_socket import serve_recording


def build_router(notes: LiveVoiceNotes, writer: AudioStreamWriter, *,
                 clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> APIRouter:
    router = APIRouter()

    @router.get("/voice-notes/{native_meeting_id}/stream")
    async def voice_note_stream_without_upgrade(native_meeting_id: str):
        """The row is the socket's upgrade request; a plain GET is told so (426), never served."""
        return JSONResponse(status_code=426, headers={"Upgrade": "websocket"},
                            content={"detail": "this is a WebSocket: connect with an Upgrade request"})

    @router.websocket("/voice-notes/{native_meeting_id}/stream")
    async def voice_note_stream_socket(ws: WebSocket, native_meeting_id: str):
        await serve_recording(ws, native_meeting_id, notes, writer, clock=clock, sleep=sleep)

    return router


def build_recorder_router() -> APIRouter:
    router = APIRouter()
    router.add_api_route("/voice-notes/recorder", record_voice_note, methods=["POST"],
                         dependencies=[Depends(require_person)])
    return router
