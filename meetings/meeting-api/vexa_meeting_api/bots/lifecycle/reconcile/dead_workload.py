"""The runtime reported that a bot's workload ended: end its meeting if the bot never said so itself.

Evidence, not a timer: this runs on the runtime's callback, ahead of any sweep. Without it a bot killed
before its last report leaves its meeting ``stopping``, and the sweep deletes an unknown workload for ever.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Awaitable, Callable, Optional

from vexa_meeting_api.bots.lifecycle.reconcile.stage import WAS_ACTIVE_STATUSES, failed_event
from vexa_meeting_api.bots.lifecycle.reconcile.workload_probe import TERMINAL_WORKLOAD_STATES
from vexa_meeting_api.meeting.tables.statuses import PRE_ACTIVE_STATUSES


async def synthesize_terminal_for_dead_workload(
    repo: Any,
    workload_id: Optional[str],
    state: Optional[str],
    drive_terminal: Callable[[dict], Awaitable[Any]],
    *,
    event_at: Optional[str] = None,
    log: Any,
) -> bool:
    """End the meeting of a workload the runtime confirmed ended. True when an end was driven.

    A bot that never became ``active`` ends ``failed``; one that did ends ``completed``. A meeting already
    ended, or a state that is no end, changes nothing. Never raises: the sweeps stand behind it."""
    if not workload_id or state not in TERMINAL_WORKLOAD_STATES or repo is None:
        return False
    info = await _meeting_of_workload(repo, workload_id, log)
    if not info or not info.get("session_uid"):
        return False
    if info.get("respawn_retired"):
        # A pod Google Meet refused, while the meeting waits for its next pod (meet_respawn/): this
        # workload's end is that attempt's end, not the meeting's.
        log.info("runtime-callback: workload %s is a refused Meet attempt; meeting %s awaits its next pod",
                 workload_id, info.get("meeting_id"))
        return False
    event = _terminal_event(info, state)
    if event is None:
        return False
    produced_at = _runtime_event_timestamp(event_at)
    if produced_at is not None:
        event["timestamp"] = produced_at
    try:
        await drive_terminal(event)
        log.info("runtime-callback: drove synthetic %s for meeting %s (workload %s %s, was %s)",
                 event["status"], info.get("meeting_id"), workload_id, state, info.get("status"))
        return True
    except Exception as e:  # noqa: BLE001
        log.warning("runtime-callback: synthetic terminal POST failed for %s: %s", workload_id, type(e).__name__)
        return False


async def synthesize_failed_for_dead_workload(
    repo: Any,
    workload_id: Optional[str],
    state: Optional[str],
    drive_failed: Callable[[dict], Awaitable[Any]],
    *,
    log: Any,
) -> bool:
    """The same for a bot that never became ``active``; False and no change for any other meeting."""
    if not workload_id or state not in TERMINAL_WORKLOAD_STATES or repo is None:
        return False
    info = await _meeting_of_workload(repo, workload_id, log)
    if not info or info.get("status") not in PRE_ACTIVE_STATUSES:
        return False
    return await synthesize_terminal_for_dead_workload(repo, workload_id, state, drive_failed, log=log)


async def _meeting_of_workload(repo: Any, workload_id: str, log: Any) -> Optional[dict]:
    """The session, status and stop flag of this workload's meeting; None when it cannot be read."""
    try:
        return await repo.find_by_container(bot_container_id=workload_id)
    except Exception as e:  # noqa: BLE001
        log.warning("runtime-callback: find_by_container failed for %s: %s", workload_id, type(e).__name__)
        return None


def _terminal_event(info: dict, state: str) -> Optional[dict]:
    """The lifecycle.v1 event for the row's stage; None for a meeting that has ended."""
    status, session_uid = info.get("status"), info["session_uid"]
    if status in PRE_ACTIVE_STATUSES:
        stop_requested = bool(info.get("stop_requested"))
        event = failed_event(
            session_uid=session_uid, status=status, stop_requested=stop_requested,
            reason=_never_admitted_reason(status, state, stop_requested), source="runtime_destroy",
        )
        if status != "needs_help":
            # `needs_help` is no lifecycle.v1 FailureStage: the record's own trail gives the stage then.
            event["failure_stage"] = status
        if stop_requested:
            event["data"] = {"stop_requested": True}
        return event
    if status in WAS_ACTIVE_STATUSES:
        event = {
            "connection_id": session_uid,
            "status": "completed",
            "completion_reason": "stopped" if status == "stopping" else "left_alone",
            "reason": f"stopped (workload {state}, confirmed by runtime)",
        }
        if status == "stopping":
            event["data"] = {"stop_requested": True}
        return event
    return None


def _never_admitted_reason(status: str, state: str, stop_requested: bool) -> str:
    if stop_requested:
        return f"stopped by the user at {status} (never admitted)"
    if status == "awaiting_admission":
        return f"workload {state} while awaiting admission (never admitted)"
    if status == "needs_help":
        return f"workload {state} while waiting for human help (never admitted)"
    return f"workload {state} before the bot reported (never started)"


def _runtime_event_timestamp(value: Any) -> Optional[str]:
    """The runtime's own time of the event, or None when it sent none with a time zone."""
    if not isinstance(value, str) or not value.strip():
        return None
    timestamp = value.strip()
    try:
        parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    except ValueError:
        return None
    return timestamp if parsed.tzinfo is not None else None
