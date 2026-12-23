"""After the answer: delete the workload of every stopped bot that may never have heard the command.

A booting bot may not have subscribed to its channel yet, so the leave can be lost, and it has no recording to
finish. A bot in the meeting is trusted to leave by itself. Nothing here raises; what does not work is left for
the reconcile sweep.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any, Coroutine, Iterable, Optional

from vexa_meeting_api.bots.lifecycle import meet_respawn
from vexa_meeting_api.bots.lifecycle.stop.endings import end_between_pods, end_unstarted
from vexa_meeting_api.bots.lifecycle.stop.ports import StopRows, Workloads
from vexa_meeting_api.bots.spawn.ports import WORKLOAD_LEFT, WorkloadUnknown, quiet_since
from vexa_meeting_api.doors.outbound.runtime_fault import for_log
from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.meeting.tables.statuses import REQUESTED_STALE_S
from vexa_meeting_api.meeting.tables.statuses import PRE_ACTIVE_STATUSES

#: Waits between tries to delete a workload whose row ends once it is gone.
TEARDOWN_RETRY_S = (1.0, 5.0, 15.0)

DELETED, UNKNOWN = "deleted", "unknown"

#: The teardowns running outside a request, held until done: a bare task can be collected.
RUNNING: set[asyncio.Task] = set()


async def teardown_stopped(rows: StopRows, workloads: Optional[Workloads], live: list[dict], stale: dict) -> None:
    """Delete the workload of each stopped row whose bot has not reached the meeting, then end the rows that
    have no bot to report their end: a Meet meeting between two pods, and a `stale` one.

    Each row is read again first. A start racing the stop writes its workload after the stop's first read, and
    the two sides agree on an order: the stop writes the flag, then reads the workload; the start writes the
    workload, then reads the flag. One of them always sees the other. While the runtime does not answer, the
    row keeps its status and its workload.
    """
    for row in live:
        fresh = await reread(rows, row)
        if fresh.get("status") not in PRE_ACTIVE_STATUSES or row["id"] in stale:
            continue
        data, container = fresh.get("data"), fresh.get("bot_container_id")
        between = meet_respawn.waiting_on_respawn(data)
        due = between and meet_respawn.next_is_due(data)
        if between and not due and (not container or meet_respawn.retired_workload(data, container)):
            continue    # the next pod is starting and not named yet: that start reads the stop and ends the row
        gone = await _delete(workloads, row["id"], container, retry=between)
        if between and (gone == DELETED or (gone == UNKNOWN and due)):
            await end_between_pods(rows, fresh)
    for meeting_id, container in stale.items():
        fresh = await reread(rows, {"id": meeting_id, "status": "requested"})
        if fresh.get("status") == "requested" and await _delete(workloads, meeting_id, container, retry=True):
            await end_unstarted(rows, {"id": meeting_id}, workload=container)


def spawn_teardown(rows: StopRows, workloads: Optional[Workloads], live: list[dict], stale: dict) -> None:
    """`teardown_stopped` on a task of its own, for a stop with no answer to run it after."""
    if live or stale:
        _run_apart(teardown_stopped(rows, workloads, list(live), stale))


def spawn_delete_left(rows: StopRows, workloads: Optional[Workloads], left: dict) -> None:
    """Delete, on a task of its own, the workloads named by rows a new start has ended. The start does not
    wait for it."""
    if left:
        _run_apart(_delete_left(rows, workloads, left))


def named_by_stale(rows: Iterable[dict]) -> dict:
    """`{meeting id: workload}` of the `requested` rows that name a workload and had no change for
    REQUESTED_STALE_S before this stop. Whether one has a session is asked under the row lock."""
    now = datetime.now(timezone.utc)
    return {row["id"]: row["bot_container_id"] for row in rows
            if row.get("status") == "requested" and row.get("bot_container_id")
            and (since := quiet_since("requested", row.get("updated_at"), None, 0)) is not None
            and (now - since).total_seconds() > REQUESTED_STALE_S}


async def reread(rows: StopRows, row: dict) -> dict:
    """The row as the store has it now. The row as given when the store cannot say: a failed read must not
    fail the stop."""
    getter = getattr(rows, "get_meeting", None)
    if getter is None:
        return row
    try:
        fresh = await getter(row["id"])
    except Exception:  # noqa: BLE001
        return row
    return fresh if isinstance(fresh, dict) else row


async def _delete_left(rows: StopRows, workloads: Optional[Workloads], left: dict) -> None:
    """A workload that could not be deleted stays named on its row, and the reconcile sweep goes on with it."""
    for meeting_id, workload in left.items():
        if workloads is None or not await _delete(workloads, meeting_id, workload, retry=True):
            continue
        try:
            await rows.merge_meeting_data(meeting_id, {WORKLOAD_LEFT: None}, quiet=True)
        except Exception as e:  # noqa: BLE001  the sweep asks the runtime once more
            log_teardown_failed(meeting_id, workload, e)


async def _delete(workloads: Optional[Workloads], meeting_id: Any, container: Optional[str], *,
                  retry: bool) -> Optional[str]:
    """DELETED (nothing to delete counts), UNKNOWN to the runtime, or None when it gave no answer, after
    TEARDOWN_RETRY_S where `retry` is asked for."""
    if not container or workloads is None:
        return DELETED
    for wait in (*(TEARDOWN_RETRY_S if retry else ()), None):
        try:
            await workloads.delete_workload(container)
            return DELETED
        except Exception as e:  # noqa: BLE001
            if isinstance(e, WorkloadUnknown) and retry:
                return UNKNOWN
            if wait is None:
                log_teardown_failed(meeting_id, container, e)
            else:
                await asyncio.sleep(wait)
    return None


def _run_apart(work: Coroutine) -> None:
    task = asyncio.get_running_loop().create_task(work)
    RUNNING.add(task)
    task.add_done_callback(RUNNING.discard)


def log_teardown_failed(meeting_id: Any, workload_id: str, err: Exception) -> None:
    """A workload the runtime does not know is the louder of the two: a container may still be running, and
    the meeting stays `stopping` until the sweep gets a confirmed teardown."""
    unconfirmed = isinstance(err, WorkloadUnknown)
    log_event(
        "stop_workload_teardown_unconfirmed" if unconfirmed else "stop_workload_teardown_failed",
        audience="system",
        level="error" if unconfirmed else "warning",
        span="bots.stop",
        fields={"meeting_id": meeting_id, "workload_id": workload_id, **for_log(err)},
    )
