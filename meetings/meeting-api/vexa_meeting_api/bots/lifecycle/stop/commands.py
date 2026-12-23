"""The leave command (acts.v1), and the channel it goes on: each bot listens on its own meeting's."""
from __future__ import annotations

from typing import Any

from vexa_meeting_api.bots.commands.channel import bot_command_channel

#: The stop path's name for the same channel.
leave_command_channel = bot_command_channel


def leave_command_payload(meeting_id: Any) -> dict:
    """The leave command's body."""
    return {"action": "leave", "meeting_id": meeting_id}
