"""Which room of a declared server is waited for, and by which meeting.

A launch writes its room down (`grants.py`); the door reads it (`door.py`). A room that is not written down has no
meeting, so its sound is refused.
"""
from __future__ import annotations

import hashlib
import unicodedata
from typing import Optional, Protocol
from urllib.parse import quote, unquote, urlsplit

from vexa_meeting_api.bots.spawn.workload_redis import voice_note_stream
from vexa_meeting_api.outputs.voice_notes.ports import AudioStreamWriter

#: Longer than any meeting, so an entry nobody took back still goes.
EXPECTED_TTL_SEC = 24 * 3600
MAX_ROOM_CHARS = 512


def room_node(name: str) -> Optional[str]:
    """The name of a room as Jitsi's own page makes it for its server (``getBackendSafeRoomName`` of jitsi-meet):
    decoded, NFKC, lowercase, and percent-encoded again in lowercase. None when it cannot be one."""
    try:
        name = unquote(name, errors="strict")
    except UnicodeDecodeError:
        pass
    name = unicodedata.normalize("NFKC", name).lower()
    if not name.strip() or len(name) > MAX_ROOM_CHARS or "/" in name:
        return None
    try:
        return quote(name, safe="-_.!~*'()").lower()
    except UnicodeEncodeError:
        return None


def sent_room(node: str) -> Optional[str]:
    """The room a server names, or None when Jitsi's page could not have made that name. It is never decoded: to the
    server ``board`` and ``%62oard`` are two rooms, and a guest who opens the second must not reach the first."""
    return node if node and room_node(node) == node else None


def room_of_link(url: Optional[str]) -> Optional[tuple[str, str]]:
    """``(host, room)`` of a meeting link, or None."""
    try:
        parts = urlsplit(url or "")
        host = (parts.hostname or "").lower()
    except ValueError:
        return None
    room = room_node(parts.path.strip("/"))
    if parts.scheme != "https" or not host or room is None:
        return None
    return host, room


class ExpectedRooms(Protocol):
    """``run`` names one run of a meeting: ``<meeting id>:<session>``."""

    async def expect(self, server_id: str, room: str, run: str) -> None: ...

    async def run_for(self, server_id: str, room: str) -> Optional[str]: ...

    async def forget(self, server_id: str, room: str, run: str) -> None:
        """Only this run's own entry: a later run of the room keeps its."""
        ...

    async def first_start(self, server_id: str, conference: str) -> bool:
        """True once for each conference: a meeting somebody stopped is not started again by itself."""
        ...

    async def start_again(self, server_id: str, conference: str) -> None:
        """The conference's start did not happen: the next ``first_start`` is True again."""
        ...


async def drop_unless_expected(rooms: ExpectedRooms, writer: AudioStreamWriter, server_id: str, room: str,
                               run: str) -> None:
    """Remove the stream of ``run``'s meeting, unless the room still waits for that meeting: it may have been
    continued before the end of its last run was told, and the stream is the new run's then."""
    meeting = run.split(":")[0]
    if not (await rooms.run_for(server_id, room) or "").startswith(f"{meeting}:"):
        await writer.drop(voice_note_stream(int(meeting)))


class InMemoryExpectedRooms:
    def __init__(self) -> None:
        self.runs: dict[tuple[str, str], str] = {}
        self.started: set[tuple[str, str]] = set()

    async def expect(self, server_id: str, room: str, run: str) -> None:
        self.runs[(server_id, room)] = run

    async def run_for(self, server_id: str, room: str) -> Optional[str]:
        return self.runs.get((server_id, room))

    async def forget(self, server_id: str, room: str, run: str) -> None:
        if self.runs.get((server_id, room)) == run:
            del self.runs[(server_id, room)]

    async def first_start(self, server_id: str, conference: str) -> bool:
        key = (server_id, conference)
        if key in self.started:
            return False
        self.started.add(key)
        return True

    async def start_again(self, server_id: str, conference: str) -> None:
        self.started.discard((server_id, conference))


_FORGET = "if redis.call('GET', KEYS[1]) == ARGV[1] then return redis.call('DEL', KEYS[1]) end return 0"


class RedisExpectedRooms:
    """The same over the service's own Redis connection. A key holds a hash of the room, never its name."""

    def __init__(self, client) -> None:
        self._r = client

    async def expect(self, server_id: str, room: str, run: str) -> None:
        await self._r.set(_key("room", server_id, room), run, ex=EXPECTED_TTL_SEC)

    async def run_for(self, server_id: str, room: str) -> Optional[str]:
        raw = await self._r.get(_key("room", server_id, room))
        return raw.decode() if isinstance(raw, bytes) else raw

    async def forget(self, server_id: str, room: str, run: str) -> None:
        await self._r.eval(_FORGET, 1, _key("room", server_id, room), run)

    async def first_start(self, server_id: str, conference: str) -> bool:
        return bool(await self._r.set(_key("started", server_id, conference), "1", nx=True, ex=EXPECTED_TTL_SEC))

    async def start_again(self, server_id: str, conference: str) -> None:
        await self._r.delete(_key("started", server_id, conference))


def _key(what: str, server_id: str, name: str) -> str:
    return f"jitsi_bridge:{what}:{server_id}:{hashlib.sha256(name.encode('utf-8', 'surrogatepass')).hexdigest()}"
