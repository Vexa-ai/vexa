"""The leave command (acts.v1). It goes on the bot's command channel (``bot_command_channel``): each bot
listens on its own meeting's."""
from __future__ import annotations

from typing import Any


def leave_command_payload(meeting_id: Any) -> dict:
    """The leave command's body."""
    return {"action": "leave", "meeting_id": meeting_id}
