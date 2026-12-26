"""Rows a stop ends itself, because no bot exists to report the end.

All of them land on `failed` with completion reason `stopped`. `completed` is reachable only from `active`, and
every reader takes a completed row as proof that the bot was in the room. A `stopped` end is also what keeps
the calendar from sending another bot to the same occurrence (`lifecycle/occurrence.py`).
"""
from __future__ import annotations

from typing import Optional

from vexa_meeting_api.bots.lifecycle import meet_respawn
from vexa_meeting_api.bots.lifecycle.stop.ports import StopRows
from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.meeting.tables.statuses import PRE_ACTIVE_STATUSES

#: A row that has a time but no bot: no workload, no session, nothing listening for a command. Left with only
#: a `stop_requested` flag it would still read as due, and be sent its bot.
PLANNED_STATUSES = frozenset({"scheduled", "idle", "queued"})

CANCELLED_REASON = "stopped"


async def cancel_planned(rows: StopRows, row: dict) -> bool:
    """End a planned meeting the user stopped before any bot was sent. False when the row is no longer a plan.

    No failure stage is written: no bot ran, so there is no stage to name.
    """
    ended = await rows.fail_meeting(
        meeting_id=row["id"],
        reason="cancelled by the user before the bot was dispatched",
        failure_stage=None,
        completion_reason=CANCELLED_REASON,
        # A queued request's stored start (it carries the meeting passcode) goes in the same write,
        # whatever status the row was read with: it may have been queued since that read.
        data={"stop_requested": True, "queued_request": None},
        only_if=lambda status, data: status in PLANNED_STATUSES,
    )
    if ended is None:
        return False
    log_event(
        "stop_cancelled_planned", audience="user", span="bots.stop",
        user_id=row.get("user_id"), meeting_id=str(row["id"]),
        fields={"was_status": row.get("status"), "native_meeting_id": row.get("native_meeting_id")},
    )
    return True


async def end_unstarted(rows: StopRows, row: dict, workload: Optional[str] = None) -> None:
    """End a stopped `requested` row that has no session and names `workload` (None: names none), both
    checked under the row lock."""
    await rows.fail_meeting(
        meeting_id=row["id"],
        reason="stopped by the user before any bot started",
        failure_stage="requested",
        completion_reason=CANCELLED_REASON,
        data={"stop_requested": True},
        unstarted_only=True,
        workload=workload,
    )


async def end_between_pods(rows: StopRows, row: dict) -> None:
    """End a Google Meet meeting stopped while it waited for its next bot pod, and cancel that pod.

    Asked again under the row lock: a meeting whose next bot has reported since is stopped like any live one.
    """
    block = dict((row.get("data") or {}).get(meet_respawn.KEY) or {})
    block["state"] = meet_respawn.CANCELLED
    block.pop("next_at", None)
    was_due = meet_respawn.next_is_due(row.get("data"))
    await rows.fail_meeting(
        meeting_id=row["id"],
        reason="stopped by the user while the next bot was due (Google Meet refused the last one)",
        failure_stage="joining",
        completion_reason=CANCELLED_REASON,
        data={"stop_requested": True, meet_respawn.KEY: block},
        only_if=lambda status, data: (status in PRE_ACTIVE_STATUSES
                                      and meet_respawn.waiting_on_respawn(data)
                                      and meet_respawn.next_is_due(data) == was_due),
    )
