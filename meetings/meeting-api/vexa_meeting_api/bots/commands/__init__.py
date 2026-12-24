"""Commands to a running bot (acts.v1): where they are published, which bot they reach, and what became of them."""
from vexa_meeting_api.bots.commands.act_results import ACT_RESULT_TTL_SEC, ActResults
from vexa_meeting_api.bots.commands.channel import bot_command_channel, CommandPublisher
from vexa_meeting_api.bots.commands.errors import NoActiveMeeting, UnsupportedPlatform
from vexa_meeting_api.bots.commands.fakes import InMemoryCommandPublisher
from vexa_meeting_api.bots.commands.room import (
    active_rows, ActiveRows, require_platform, SUPPORTED_PLATFORMS,
)

__all__ = [
    "ACT_RESULT_TTL_SEC",
    "ActResults",
    "ActiveRows",
    "CommandPublisher",
    "InMemoryCommandPublisher",
    "NoActiveMeeting",
    "SUPPORTED_PLATFORMS",
    "UnsupportedPlatform",
    "active_rows",
    "bot_command_channel",
    "require_platform",
]
