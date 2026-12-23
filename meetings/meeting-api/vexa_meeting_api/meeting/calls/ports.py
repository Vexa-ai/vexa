"""What the module asks of a room service."""
from __future__ import annotations

from typing import Protocol


class CallRooms(Protocol):
    async def create_room(self, room: str, *, metadata: dict, empty_timeout_sec: int,
                          departure_timeout_sec: int, max_participants: int) -> dict: ...

    async def update_metadata(self, room: str, metadata: dict) -> dict: ...

    async def list_participants(self, room: str) -> list[dict]: ...

    async def delete_room(self, room: str) -> None: ...
