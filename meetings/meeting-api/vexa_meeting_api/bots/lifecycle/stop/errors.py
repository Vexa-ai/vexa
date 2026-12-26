"""Why a stop could not be sent on. No bot to stop, and a platform we do not join, are `bots/commands`' errors."""
from __future__ import annotations


class CommandBusUnavailable(Exception):
    """The leave command could not be published. The stop is already stored on the rows, so the reconcile
    sweep finishes it; a retry sends the command again."""

    def __init__(self) -> None:
        super().__init__(
            "stop command bus (redis) unavailable; the stop is recorded and will "
            "reconcile when redis returns — retry to re-issue the leave")
