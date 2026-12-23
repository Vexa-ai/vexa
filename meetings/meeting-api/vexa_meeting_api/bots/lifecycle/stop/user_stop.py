"""What a user stop means for a meeting's status (lifecycle.v1): never a failure of the bot.

The ending always has the reason `stopped` and the source `user_stop`. Its status is the one the transition
table allows from where the bot was: `completed` once active, `failed` before.
"""
from __future__ import annotations

import json
from typing import Any

from vexa_meeting_api.bots.commands.channel import CommandPublisher
from vexa_meeting_api.bots.lifecycle.record import MeetingRecord
from vexa_meeting_api.bots.lifecycle.status import (
    USER_STOP_REASON,
    BotStatus,
    CompletionReason,
    TransitionSource,
    dominant_completion_reason,
)
from vexa_meeting_api.bots.lifecycle.stop.commands import leave_command_channel, leave_command_payload

__all__ = [
    "USER_STOP", "USER_STOP_REASON", "classify_user_stop", "dominant_completion_reason",
    "leave_command_channel", "leave_command_payload", "request_stop", "stop_event_for",
]

USER_STOP = TransitionSource.USER_STOP


async def request_stop(record: MeetingRecord, publisher: CommandPublisher, *, meeting_id: Any) -> dict:
    """Flag the record stop-requested and publish the leave command. Returns the command sent.

    The status does not move here: the bot's own ending event moves it. A second stop publishes again.
    """
    record.stop_requested = True
    channel, payload = leave_command_channel(meeting_id), leave_command_payload(meeting_id)
    await publisher.publish(channel, json.dumps(payload))
    return {"channel": channel, "payload": payload}


def classify_user_stop(record: MeetingRecord) -> tuple[BotStatus, CompletionReason]:
    """The ending a user stop resolves to from the record's current status."""
    if record.status is BotStatus.ACTIVE:
        return (BotStatus.COMPLETED, CompletionReason.STOPPED)
    return (BotStatus.FAILED, CompletionReason.STOPPED)


def stop_event_for(record: MeetingRecord, *, exit_code: int = 0) -> dict:
    """The lifecycle.v1 ending event a bot emits after it honoured a leave command."""
    status, reason = classify_user_stop(record)
    return {
        "connection_id": record.connection_id,
        "status": status.value,
        "exit_code": exit_code,
        "completion_reason": reason.value,
    }
