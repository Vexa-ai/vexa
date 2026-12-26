"""What a launch with this source needs: its room is written down for the door, and the bot is told its stream."""
from __future__ import annotations

from typing import Any, Mapping

from vexa_meeting_api.bots.spawn.source import SourceAsk, SourceGrant, SourceGrantFailed
from vexa_meeting_api.bots.spawn.workload_redis import voice_note_stream
from vexa_meeting_api.outputs.voice_notes.ports import AudioStreamWriter
from vexa_meeting_api.platforms.jitsi_bridge.rooms import ExpectedRooms, drop_unless_expected, room_of_link
from vexa_meeting_api.platforms.jitsi_bridge.servers import DeclaredServers


class JitsiBridgeGrants:
    """Implements `bots.spawn.source.SourceGrants`."""

    def __init__(self, servers: DeclaredServers, rooms: ExpectedRooms, writer: AudioStreamWriter) -> None:
        self._servers, self._rooms, self._writer = servers, rooms, writer

    async def make(self, ask: SourceAsk) -> SourceGrant:
        """Raises `SourceGrantFailed` unless the link is a room of a server this very person declared."""
        link = room_of_link(ask.meeting_url)
        if link is None:
            raise SourceGrantFailed("jitsi_link_not_readable")
        host, room = link
        server = self._servers.of_owner(ask.user_id, host)
        if server is None:
            raise SourceGrantFailed("jitsi_server_not_declared")
        # The one stream this bot's Redis user may read. Emptied first: a meeting that is continued would
        # otherwise read the end of its last run.
        stream = voice_note_stream(ask.meeting_id)
        await self._writer.drop(stream)
        run = f"{ask.meeting_id}:{ask.session_uid}"
        await self._rooms.expect(server.server_id, room, run)
        return SourceGrant(grant={"stream": stream},
                           keep={"server": server.server_id, "room": room, "run": run})

    async def forget(self, keep: Mapping[str, Any]) -> None:
        server, room, run = str(keep["server"]), str(keep["room"]), str(keep["run"])
        await self._rooms.forget(server, room, run)
        await drop_unless_expected(self._rooms, self._writer, server, room, run)
