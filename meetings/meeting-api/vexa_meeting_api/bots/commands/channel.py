"""The channel a running bot listens on for commands (acts.v1), one per meeting, and the port that publishes on it."""
from __future__ import annotations

from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class CommandPublisher(Protocol):
    """The publish side of the command bus. A Redis client satisfies it as it is."""

    async def publish(self, channel: str, message: str) -> Any:
        """Publish one JSON command; answers how many subscribers received it."""
        ...


def bot_command_channel(meeting_id: Any) -> str:
    """The pub/sub channel a meeting's bot listens on for commands."""
    return f"bot_commands:meeting:{meeting_id}"
