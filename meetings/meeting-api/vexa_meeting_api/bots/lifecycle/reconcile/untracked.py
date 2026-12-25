"""A workload the runtime does not know: wait a bounded time, then fail the meeting with the evidence.

A runtime that restarted may know its workloads again in a moment, so one "not known" ends nothing. But
where the bots died with the runtime no word will ever come, and without a bound each sweep would log the
same error for ever. Only a continuous window longer than the grace ends the meeting.
"""
from __future__ import annotations

from typing import Any, Awaitable, Callable, Optional

from vexa_meeting_api.bots.lifecycle.reconcile.stage import failed_event, not_stored
from vexa_meeting_api.machinery.infra.logs import fault_trace, log_event
from vexa_meeting_api.meeting.tables.statuses import PRE_ACTIVE_STATUSES

#: meeting id -> monotonic time of the first observation of the current window. Kept in this process: a
#: restart starts every window again, which only delays an end.
UNTRACKED_SINCE: dict[Any, float] = {}


def untracked_window_elapsed(
    tracker: dict, meeting_id: Any, seen: set, *, grace: float, now: float
) -> bool:
    """Record one observation. True once the window is longer than ``grace``: the first observation only
    starts it, whatever the grace."""
    seen.add(meeting_id)
    first = tracker.setdefault(meeting_id, now)
    return (now - first) > grace


def forget_tracked_again(tracker: dict, seen: set) -> None:
    """Drop every meeting not seen untracked in this sweep: its window is no longer continuous."""
    for meeting_id in [m for m in tracker if m not in seen]:
        tracker.pop(meeting_id, None)


async def escalate_untracked_zombie(
    meeting_id: Any,
    status: str,
    session_uid: str,
    bot_container_id: Optional[str],
    post_lifecycle: Callable[[dict], Awaitable[Any]],
    tracker: dict,
    *,
    grace: float,
    log: Any,
    stop_requested: bool = False,
) -> bool:
    """Fail the meeting through the bot's own lifecycle callback, with the evidence as its reason.

    False when the callback failed or could not store the end: the window stays open and the next sweep
    tries again."""
    reason = (
        f"workload {bot_container_id} untracked for >{int(grace)}s; presumed lost — "
        "runtime restart or external removal"
    )
    event = _lost_event(status, session_uid, reason, stop_requested)
    log.warning(
        "nonterminal-reconcile: meeting %s (%s) escalated to failed — %s",
        meeting_id, status, reason,
    )
    _log_untracked_escalated(meeting_id, status, bot_container_id, reason)
    try:
        status_code = await post_lifecycle(event)
        if not_stored(status_code):
            log.warning("untracked-escalation could not store the end of meeting %s → %s; the next sweep "
                        "tries again", meeting_id, status_code)
            return False
        tracker.pop(meeting_id, None)
        return True
    except Exception as error:  # noqa: BLE001
        log.error("untracked-escalation failed for meeting %s: %s", meeting_id, fault_trace(error))
        return False


def _lost_event(status: str, session_uid: str, reason: str, stop_requested: bool) -> dict:
    """``failed`` at the stage the bot was lost in. One that had been in the meeting is ``left_alone``,
    which is not retried; one that had not may be sent again."""
    if status not in PRE_ACTIVE_STATUSES:
        return {
            "connection_id": session_uid, "status": "failed", "completion_reason": "left_alone",
            "reason": reason, "failure_stage": "active",
        }
    event = failed_event(session_uid=session_uid, status=status, stop_requested=stop_requested, reason=reason)
    if status != "needs_help":
        # `needs_help` is no lifecycle.v1 FailureStage: the record's own trail gives the stage then.
        event["failure_stage"] = status
    return event


def _log_untracked_escalated(meeting_id, status, workload_id, reason) -> None:
    """``meeting_workload_untracked_escalated``, once per meeting: an ended row leaves the sweep's list."""
    try:
        log_event("meeting_workload_untracked_escalated", audience="system", level="warning",
                  span="reconcile.liveness",
                  fields={"meeting_id": meeting_id, "status": status,
                          "workload_id": workload_id, "reason": reason})
    except Exception:  # noqa: BLE001
        pass
