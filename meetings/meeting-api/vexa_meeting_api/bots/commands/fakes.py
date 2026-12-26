"""A command bus in memory, so a command can be sent with no Redis."""
from __future__ import annotations

from typing import Any


class InMemoryCommandPublisher:
    """A command bus that keeps what was published, in order."""

    def __init__(self) -> None:
        self.published: list[tuple[str, str]] = []

    async def publish(self, channel: str, message: str) -> Any:
        self.published.append((channel, message))
        return 0
