"""Why no bot can be addressed: the platform is not one we join, or the caller has no bot in the room."""
from __future__ import annotations


class NoActiveMeeting(Exception):
    """The caller has no row left to stop for this room."""

    def __init__(self) -> None:
        super().__init__("No active meeting for this bot")


class UnsupportedPlatform(Exception):
    """The platform in the path is not one the route accepts."""

    def __init__(self, platform: str, supported: frozenset[str]) -> None:
        super().__init__(
            f"unsupported platform '{platform}' — must be one of: {', '.join(sorted(supported))}")
