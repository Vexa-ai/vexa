"""The stand-in room service: rooms held in memory, so a call starts and ends with no LiveKit."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class InMemoryCallRooms:
    """The offline room service (tests, the in-process app)."""

    rooms: dict = field(default_factory=dict)
    deleted: list = field(default_factory=list)

    async def create_room(self, room: str, *, metadata: dict, empty_timeout_sec: int,
                          departure_timeout_sec: int, max_participants: int) -> dict:
        self.rooms[room] = {"metadata": dict(metadata), "empty_timeout": empty_timeout_sec,
                            "departure_timeout": departure_timeout_sec,
                            "max_participants": max_participants}
        return {"name": room}

    async def update_metadata(self, room: str, metadata: dict) -> dict:
        self.rooms[room]["metadata"] = dict(metadata)
        return {"name": room}

    async def delete_room(self, room: str) -> None:
        self.rooms.pop(room, None)
        self.deleted.append(room)

    async def list_participants(self, room: str) -> list[dict]:
        return list((self.rooms.get(room) or {}).get("participants") or [])
