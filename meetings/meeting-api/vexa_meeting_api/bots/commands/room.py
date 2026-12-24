"""The room a `/bots/{platform}/{native_meeting_id}` route names: on which platform, and which of the
caller's bots are still running in it."""
from __future__ import annotations

from typing import Protocol, runtime_checkable

from vexa_meeting_api.bots.commands.errors import UnsupportedPlatform

# The sealed api.v1 `Platform` enum, as the path parameter accepts it.
SUPPORTED_PLATFORMS = frozenset({
    "google_meet", "zoom", "teams", "jitsi", "browser_session", "voice_note", "vexa_call",
    "discord", "nextcloud_talk", "telemost",
})


@runtime_checkable
class ActiveRows(Protocol):
    """The meeting rows, as far as finding a running bot reads them."""

    async def find_active_rows(self, user_id: int, platform: str,
                               native_meeting_id: str) -> list[dict]:
        """Every row of the user for the room that has not ended, newest first."""
        ...


def require_platform(platform: str, supported: frozenset[str] = SUPPORTED_PLATFORMS) -> None:
    """Raise UnsupportedPlatform, naming the platforms accepted, before any row is looked up:
    an unknown platform is a validation error, not a missing meeting."""
    if platform not in supported:
        raise UnsupportedPlatform(platform, supported)


async def active_rows(rows: ActiveRows, user_id: int, platform: str,
                      native_meeting_id: str) -> list[dict]:
    """Every row of the caller for the room that has not ended, newest first.

    A store with only `find_active`, which answers the newest one, is read through that.
    """
    find_rows = getattr(rows, "find_active_rows", None)
    if find_rows is not None:
        return list(await find_rows(user_id, platform, native_meeting_id) or ())
    newest = await rows.find_active(user_id, platform, native_meeting_id)
    return [newest] if newest else []
