"""What a workload's state, as the runtime reports it, means for its meeting.

A started bot reports its own status. The runtime's word counts when the bot cannot speak: its workload never
started, or is gone without a last event. Then the workload's end is the evidence that the meeting ended.
"""
from __future__ import annotations

import logging
from typing import Any, Optional

from vexa_meeting_api.bots.lifecycle import meet_respawn
from vexa_meeting_api.bots.lifecycle.callbacks.apply import apply_lifecycle_event
from vexa_meeting_api.bots.lifecycle.callbacks.ports import CallbackParts
from vexa_meeting_api.bots.lifecycle.occurrence import TERMINAL_STATUSES
from vexa_meeting_api.bots.lifecycle.reconcile import synthesize_terminal_for_dead_workload
from vexa_meeting_api.bots.lifecycle.status import TransitionSource
from vexa_meeting_api.bots.lifecycle.stop.teardown import spawn_delete_left
from vexa_meeting_api.bots.spawn.ports import START_FAILED
from vexa_meeting_api.machinery.infra.logs import log_event

SPAN = "runtime.callback"
_log = logging.getLogger("meeting_api.runtime.callback")


async def handle_runtime_event(parts: CallbackParts, body: dict) -> None:
    """Take one runtime.v1 workload callback. Never raises: the runtime is always answered `accepted`."""
    workload_id = body.get("workloadId") or body.get("workload_id")
    state = body.get("state")
    log_event("runtime_callback", audience="system", span=SPAN, fields={"workload_id": workload_id, "state": state})
    try:
        heard = await _note_failed_start(parts, body, workload_id)
        if _start_is_settled(body, heard):
            await _end_meeting_of_dead_workload(parts, body, workload_id, state)
            if heard:
                spawn_delete_left(parts.meetings, parts.runtime, {heard["meeting_id"]: workload_id})
        if state == "destroyed" and parts.bot_redis is not None:
            await _revoke_redis_user_of_ended_bot(parts, workload_id)
    except Exception as e:  # noqa: BLE001
        log_event("runtime_callback_terminal_error", audience="system", level="warning", span=SPAN,
                  fields={"error": str(e)})


async def _note_failed_start(parts: CallbackParts, body: dict, workload_id: Any) -> Optional[dict]:
    """Keep on the row that the runtime said the start failed; what the row has now heard of that start.
    None for any other callback."""
    if body.get("stopReason") != START_FAILED:
        return None
    return await parts.meetings.note_start(bot_container_id=workload_id, heard=START_FAILED)


def _start_is_settled(body: dict, heard: Optional[dict]) -> bool:
    """False for a failed start whose create call may still be open: that call gets the same answer, and the
    start that made it ends its own row, with the runtime's reason. True once it got no answer (`both`)."""
    return body.get("stopReason") != START_FAILED or bool(heard and heard["both"])


async def _end_meeting_of_dead_workload(parts: CallbackParts, body: dict, workload_id: Any, state: Any) -> None:
    """A dead workload ends its meeting: `failed` when the bot never got in, `completed` when it had. Any other
    state, and a meeting that has ended, change nothing."""
    async def drive(event: dict) -> int:
        return await _drive_terminal(parts, event)

    await synthesize_terminal_for_dead_workload(
        parts.meetings, workload_id, state, drive, event_at=body.get("at"), log=_log)


async def _drive_terminal(parts: CallbackParts, event: dict) -> int:
    """Apply the end through the shared entry, forced past a record that is behind the row. A Meet bot whose
    pod died before the lobby may get its next pod instead."""
    try:
        if await meet_respawn.on_bot_terminal(parts.meetings, event) is not None:
            return 200
    except Exception:  # noqa: BLE001  the end applies as it would without a respawn
        pass
    status_code, _ = await apply_lifecycle_event(
        parts, event, transition_source=TransitionSource.RUNTIME_DESTROY, force_terminal_on_destroy=True)
    return status_code


async def _revoke_redis_user_of_ended_bot(parts: CallbackParts, workload_id: Any) -> None:
    """The bot is gone, and so is its Redis user, where the row ended while the workload was still there."""
    info = await parts.meetings.find_by_container(bot_container_id=workload_id)
    session_uid = (info or {}).get("session_uid")
    if session_uid and info["status"] in TERMINAL_STATUSES and workload_id.endswith(session_uid[:8]):
        await parts.bot_redis.revoke(session_uid)
