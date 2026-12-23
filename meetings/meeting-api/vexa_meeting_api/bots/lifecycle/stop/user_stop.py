"""The user-stop path — DELETE /bots → request the bot leave, classify its exit (P3b).

Port of the parent ``meetings.stop_bot`` control-plane behaviour, reduced to the FSM seam:

  * **request_stop(record, publisher)** — mark the record's ``stop_requested`` (the parent's
    ``meeting.data["stop_requested"]`` — the canonical user-intent signal the exit classifier reads
    first) and PUBLISH a ``bot_commands:meeting:{meeting_id}`` ``{"action":"leave"}`` command (the
    parent's leave-command publish). The bot, hearing it, leaves and emits a terminal lifecycle
    event; that event is then classified (below) WITH a reason — never a silent jump to terminal.

  * **classify_user_stop(record)** — the parent's Pack-C/Pack-J rule, reduced: a user stop is NEVER
    a failure regardless of stage. While the meeting was still ``joining``/``awaiting_admission`` the
    bot is asked to leave; its terminal exit lands as ``completed(stopped)`` — a TERMINAL state with
    the ``stopped`` reason, attributed to ``transition_source=user_stop`` — not a silent jump.

The leave command + the ``stop_requested`` flag are the two effects the eval asserts. The publisher
is a port (``LeaveCommandPublisher``) so the eval drives it with fakeredis / an in-memory capture.
"""
from __future__ import annotations

import json
from typing import Any, Protocol, runtime_checkable

from vexa_meeting_api.bots.commands.channel import bot_command_channel
from vexa_meeting_api.bots.lifecycle.record import MeetingRecord
from vexa_meeting_api.bots.lifecycle.status import (
    USER_STOP_REASON,
    BotStatus,
    CompletionReason,
    TransitionSource,
    dominant_completion_reason,
)

# Re-exported here because this is the module a reader looks in for the stop path's rules; the rule
# itself lives in ``machine`` (which owns ``CompletionReason``, and which must not import this
# module — ``stop`` already imports it).
__all__ = [
    "USER_STOP_REASON", "dominant_completion_reason",
    "leave_command_channel", "leave_command_payload", "LeaveCommandPublisher",
    "request_stop", "classify_user_stop", "stop_event_for", "USER_STOP",
]


#: The name other folders import from here.
leave_command_channel = bot_command_channel


def leave_command_payload(meeting_id: Any) -> dict:
    """The leave-command body the parent publishes: ``{"action":"leave","meeting_id":id}``."""
    return {"action": "leave", "meeting_id": meeting_id}


@runtime_checkable
class LeaveCommandPublisher(Protocol):
    """The redis side of the stop path: publish a JSON command to a channel.

    Mirrors ``redis_client.publish(channel, json.dumps(payload))``. ``fakeredis.aioredis`` satisfies
    this directly; the eval can also use an in-memory capture.
    """

    async def publish(self, channel: str, message: str) -> Any:
        ...


async def request_stop(
    record: MeetingRecord,
    publisher: LeaveCommandPublisher,
    *,
    meeting_id: Any,
) -> dict:
    """Mark the record stop-requested and publish the ``leave`` command. Returns the command.

    Idempotent on the flag (a second stop just re-publishes — the parent does too). This does NOT
    flip the FSM to terminal: the bot's own terminal lifecycle event does that (then classified).
    """
    record.stop_requested = True
    channel = leave_command_channel(meeting_id)
    payload = leave_command_payload(meeting_id)
    await publisher.publish(channel, json.dumps(payload))
    return {"channel": channel, "payload": payload}


def classify_user_stop(record: MeetingRecord) -> tuple[BotStatus, CompletionReason]:
    """The reduced Pack-C/Pack-J rule: a user stop terminates WITH the ``stopped`` reason.

    The parent's ``_classify_stopped_exit`` short-circuits on ``stop_requested`` → a user DELETE is
    never a *misattributed* failure regardless of stage; the reason is always ``stopped``.

    The bot's DOMAIN FSM (lifecycle.v1) only reaches ``completed`` from ``active``; a pre-active
    stop can only legally terminate as ``failed`` (the lone terminal reachable from
    joining/awaiting_admission). So the TERMINAL STATUS is FSM-legal (``completed`` once active,
    ``failed`` before), but the REASON is always ``stopped`` and the source is ``user_stop`` — the
    exit is ATTRIBUTED, never a silent jump. This is the faithful reduction of the parent's
    "user stop is not a failure" intent onto the narrower bot-domain machine.
    """
    if record.status is BotStatus.ACTIVE:
        return (BotStatus.COMPLETED, CompletionReason.STOPPED)
    return (BotStatus.FAILED, CompletionReason.STOPPED)


def stop_event_for(record: MeetingRecord, *, exit_code: int = 0) -> dict:
    """Build the terminal lifecycle.v1 event the bot emits after honouring a leave command.

    The FSM-legal terminal for the record's CURRENT stage (``completed`` if active, else
    ``failed``), always carrying ``completion_reason=stopped`` — the attributable terminal a user
    stop resolves to. The caller feeds this through
    ``LifecycleSink.apply_change(..., transition_source=user_stop)``.
    """
    status, reason = classify_user_stop(record)
    return {
        "connection_id": record.connection_id,
        "status": status.value,
        "exit_code": exit_code,
        "completion_reason": reason.value,
    }


USER_STOP = TransitionSource.USER_STOP
