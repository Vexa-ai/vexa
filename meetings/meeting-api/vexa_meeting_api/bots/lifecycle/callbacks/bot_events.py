"""What the bot's own door does around the shared entry.

A Google Meet bot refused before the lobby may be followed by another pod, and a bot whose start the runtime
already declared failed may still report.
"""
from __future__ import annotations

from typing import Any, Optional

import jsonschema

from vexa_meeting_api.bots.lifecycle import meet_respawn
from vexa_meeting_api.bots.lifecycle.callbacks.apply import apply_lifecycle_event
from vexa_meeting_api.bots.lifecycle.callbacks.ports import CallbackParts
from vexa_meeting_api.bots.lifecycle.occurrence import TERMINAL_STATUSES
from vexa_meeting_api.bots.lifecycle.receiver import conforms
from vexa_meeting_api.bots.lifecycle.status import TransitionSource
from vexa_meeting_api.bots.lifecycle.stop.teardown import spawn_delete_left
from vexa_meeting_api.bots.spawn.ports import START_FAILED, START_HEARD, WORKLOAD_LEFT
from vexa_meeting_api.machinery.infra.logs import log_event


async def handle_bot_event(parts: CallbackParts, body: Any) -> tuple[int, dict]:
    """Apply one event from the bot; the HTTP status and body to answer with."""
    if _is_an_end(body):
        scheduled = await _next_meet_pod(parts, body)
        if scheduled is not None:
            # Acknowledged, not applied: the meeting stays `joining` and the next bot is due.
            return 200, {"status": "accepted", "respawn": "scheduled", "next_at": scheduled.get("next_at")}
        if meet_respawn.is_meet_refusal(body):
            body = meet_respawn.as_final_refusal(body)      # no pod left: the refusal is the meeting's end
    status_code, content = await apply_lifecycle_event(
        parts, body, transition_source=TransitionSource.BOT_CALLBACK)
    if status_code == 409 and not _is_an_end(body):
        await _stop_a_bot_that_came_after_its_end(parts, body)
    return status_code, content


def _is_an_end(body: Any) -> bool:
    return isinstance(body, dict) and body.get("status") in TERMINAL_STATUSES


async def _next_meet_pod(parts: CallbackParts, body: dict) -> Optional[dict]:
    """The next pod scheduled for this end, or None. A body that breaks the contract gets None here and its
    422 from the shared entry."""
    if parts.meetings is None:
        return None
    try:
        conforms(body, "LifecycleEvent")
        return await meet_respawn.on_bot_terminal(parts.meetings, body)
    except jsonschema.ValidationError:
        return None


async def _stop_a_bot_that_came_after_its_end(parts: CallbackParts, body: dict) -> None:
    """The runtime said that this bot's workload did not start, its row ended, and the bot reports all the
    same: delete its workload. The row stays ended. Never raises: the bot reports again."""
    session_uid = body.get("connection_id")
    try:
        row = await parts.meetings.get_meeting_by_session(session_uid=session_uid) or {}
        data, workload = row.get("data") or {}, row.get("bot_container_id")
        heard = data.get(START_HEARD) or {}
        its_start_failed = heard.get("workload") == workload and START_FAILED in heard.get("heard", ())
        if (parts.runtime is None or not workload or row["status"] != "failed" or data.get(WORKLOAD_LEFT)
                or not its_start_failed or row.get("latest_session_uid") != session_uid):
            return
        await parts.meetings.merge_meeting_data(row["id"], {WORKLOAD_LEFT: workload}, quiet=True)
        spawn_delete_left(parts.meetings, parts.runtime, {row["id"]: workload})
        log_event("bot_after_its_end_deleted", audience="system", level="warning", span="lifecycle.callback",
                  meeting_id=str(row["id"]), fields={"workload_id": workload, "reported": body.get("status")})
    except Exception as e:  # noqa: BLE001
        log_event("bot_after_its_end_not_deleted", audience="system", level="error", span="lifecycle.callback",
                  fields={"error": type(e).__name__})
