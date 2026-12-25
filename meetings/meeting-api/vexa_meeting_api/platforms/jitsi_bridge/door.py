"""One socket of a Jitsi server: prove the server, find the meeting that waits for its room, pass on what it sends.

Two sockets come here. The videobridge's carries the sound. The one of our Prosody module carries the names people
show in the room, which the bridge does not know. Only the first can start a meeting, and only when the server's owner
switched that on.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import secrets
from dataclasses import dataclass
from typing import Awaitable, Callable, Optional

from fastapi import WebSocket, WebSocketDisconnect

from vexa_meeting_api.bots.spawn.workload_redis import voice_note_stream
from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.outputs.voice_notes.ports import AudioStreamWriter
from vexa_meeting_api.platforms.jitsi_bridge import limits, messages
from vexa_meeting_api.platforms.jitsi_bridge.errors import (
    NotExpected, NotProven, NotReadable, Refused, TooFast, TooLarge,
)
from vexa_meeting_api.platforms.jitsi_bridge.rooms import ExpectedRooms, drop_unless_expected, sent_room
from vexa_meeting_api.platforms.jitsi_bridge.servers import DeclaredServers, JitsiServer

#: Starts a meeting for a room of a server whose owner switched that on. It never raises. False when nothing started
#: and a later connection of the same conference may try again.
StartRoom = Callable[[JitsiServer, str], Awaitable[bool]]


@dataclass(frozen=True)
class Door:
    servers: DeclaredServers
    rooms: ExpectedRooms
    writer: AudioStreamWriter
    start_room: Optional[StartRoom] = None
    alive_sec: float = limits.ALIVE_SEC


async def serve_sound(door: Door, ws: WebSocket, server_id: str) -> None:
    await _serve(door, ws, server_id, _Sound)


async def serve_names(door: Door, ws: WebSocket, server_id: str) -> None:
    await _serve(door, ws, server_id, _Names)


async def _serve(door: Door, ws: WebSocket, server_id: str, kind: type["_Socket"]) -> None:
    asked_room, conference = ws.query_params.get("room") or "", ws.query_params.get("meeting")
    ws.scope["query_string"] = b""      # the server's own access line would write the room's name down
    await ws.accept()
    log = {"door": kind.__name__.strip("_").lower()}
    try:
        server = door.servers.proven(server_id, _bearer(ws))
        if server is None:
            raise NotProven()
        room = sent_room(asked_room)
        if room is None:
            raise NotExpected()
        run = await door.rooms.run_for(server.server_id, room)
        if run is None and kind.may_start and await _may_start(door, server, conference):
            if not await door.start_room(server, room):
                await door.rooms.start_again(server.server_id, conference)
            run = await door.rooms.run_for(server.server_id, room)
        if run is None:
            raise NotExpected()
        log["server"] = server.server_id
        log_event("jitsi_bridge_opened", audience="system", span="jitsi_bridge", meeting_id=run.split(":")[0], fields=log)
        await kind(door, ws, server, room, run).run()
        code = 1000
    except Refused as refusal:
        log_event("jitsi_bridge_closed", audience="system", span="jitsi_bridge", fields={**log, "reason": refusal.word})
        code = refusal.code
    except WebSocketDisconnect:
        return
    with contextlib.suppress(Exception):    # they may be gone already
        await ws.close(code=code)


async def _may_start(door: Door, server: JitsiServer, conference: Optional[str]) -> bool:
    """Once for each conference, by the id Jitsi gave it: the bridge calls again after every close, and a meeting that
    was stopped must stay stopped."""
    if not server.starts_by_itself or door.start_room is None:
        return False
    if not conference or len(conference) > 128:
        return False
    return await door.rooms.first_start(server.server_id, conference)


def _bearer(ws: WebSocket) -> Optional[str]:
    scheme, _, token = (ws.headers.get("authorization") or "").strip().partition(" ")
    return token.strip() or None if scheme.lower() == "bearer" else None


class _Socket:
    may_start = False

    def __init__(self, door: Door, ws: WebSocket, server: JitsiServer, room: str, run: str) -> None:
        self.door, self.ws, self.server, self.room, self.meeting_run = door, ws, server, room, run
        self.stream = voice_note_stream(int(run.split(":")[0]))
        self.pace = limits.Pace(limits.max_messages_per_sec(), asyncio.get_running_loop().time)

    async def run(self) -> None:
        """Take messages until the server leaves, a refusal, or the end of the meeting."""
        await self.opened()
        takes = asyncio.create_task(self._take_all())
        lives = asyncio.create_task(self._while_expected())
        try:
            done, _ = await asyncio.wait({takes, lives}, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        finally:
            for task in (takes, lives):
                task.cancel()
            await asyncio.wait({takes, lives})
            # What came in after the meeting's end, and before this socket saw it, does not stay.
            await drop_unless_expected(self.door.rooms, self.door.writer, self.server.server_id, self.room, self.meeting_run)

    async def _take_all(self) -> None:
        while True:
            message = await self.ws.receive()
            if message.get("type") == "websocket.disconnect":
                return
            text = message.get("text")
            if text is None:
                raise NotReadable()
            if len(text) > limits.MAX_MESSAGE_BYTES:
                raise TooLarge()
            if not self.pace.allows():
                raise TooFast()
            try:
                if await self.take(messages.read(text)):
                    return
            except messages.BadMessage:
                raise NotReadable() from None

    async def _while_expected(self) -> None:
        while True:
            await asyncio.sleep(self.door.alive_sec)
            if await self.door.rooms.run_for(self.server.server_id, self.room) != self.meeting_run:
                raise NotExpected()
            await self.alive()

    async def write(self, entry: dict) -> None:
        await self.door.writer.append(self.stream, messages.as_bytes(entry), ttl_sec=limits.STREAM_TTL_SEC)

    async def opened(self) -> None: ...

    async def alive(self) -> None: ...

    async def take(self, message: dict) -> bool:
        """True when the server has nothing more to send."""
        raise NotImplementedError


class _Sound(_Socket):
    may_start = True

    async def opened(self) -> None:
        #: The bot listens to the newest connection only: an old one may still be delivering when the bridge
        #: has already come back.
        self.connection = secrets.token_hex(4)
        await self.write({"c": self.connection, "open": True})

    async def alive(self) -> None:
        await self.door.writer.alive(self.stream, ttl_sec=limits.STREAM_TTL_SEC)

    async def take(self, message: dict) -> bool:
        event = message["event"]
        if event == "media":
            entry = messages.media_entry(message, self.connection)
            if entry is not None:
                await self.write(entry)
        elif event == "start":
            await self.write(messages.start_entry(message, self.connection))
        elif event == "ping":
            answer = messages.pong(message)
            if answer is None:
                raise messages.BadMessage()
            await self.ws.send_text(answer)
        elif event == "session-end":
            await self.write({"c": self.connection, "over": True})
            return True
        return False


class _Names(_Socket):
    async def opened(self) -> None:
        # Names are sent only after this: a room nobody asked for tells us none.
        await self.ws.send_text(json.dumps({"event": "ready"}))

    async def take(self, message: dict) -> bool:
        if message["event"] == "participant":
            await self.write(messages.person_entry(message))
        return False
