"""What the module asks of a room service."""
from __future__ import annotations

from typing import Any, Optional, Protocol


class CallRooms(Protocol):
    async def create_room(self, room: str, *, metadata: dict, empty_timeout_sec: int,
                          departure_timeout_sec: int, max_participants: int) -> dict: ...

    async def update_metadata(self, room: str, metadata: dict) -> dict: ...

    async def read_metadata(self, room: str) -> Optional[dict]:
        """The room's notice, or None when there is no such room."""
        ...

    async def set_attributes(self, room: str, identity: str, attributes: dict) -> None:
        """Write attributes on a participant. `NoSuchCall` when they are not in the room."""
        ...

    async def remove_participant(self, room: str, identity: str) -> None:
        """Disconnect a participant and end the tokens they hold. `NoSuchCall` when they are not in the room."""
        ...

    async def list_participants(self, room: str) -> list[dict]: ...

    async def delete_room(self, room: str) -> None: ...


class LiveKitServers(Protocol):
    """Where people's own LiveKit servers are kept (credential-broker.v1 `livekit-server`)."""

    async def livekit_server(self, user_id: int, action: str, **fields: Any) -> tuple[Optional[dict], Optional[str]]:
        """`save`, `read`, `delete` or `listen`; the server without its secret, and the listener's token."""
        ...
