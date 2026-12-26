"""``requested`` meetings that never got a bot.

They hold no seat and have no bot, and they are customers' records: they are counted and left alone unless
the operator turns ending them on (``RECONCILE_END_OLD_UNSTARTED``).
"""
from __future__ import annotations

from typing import Any, Optional

from vexa_meeting_api.bots.spawn.ports import WorkloadUnknown
from vexa_meeting_api.machinery.infra.logs import fault_trace

#: The last count logged, so that an unchanged count is not logged on every tick.
UNSTARTED_LAST: dict = {}


async def unstarted_sweep(
    repo: Any, runtime: Any = None, *, end_old: bool, log: Any, last: Optional[dict] = None
) -> int:
    """``requested`` rows with no session and no change for ``REQUESTED_STALE_S``: count them, and end them
    when ``end_old`` is on. Returns how many were ended.

    One that names a workload is ended once the runtime deleted it or does not know it, and waits while the
    runtime does not answer."""
    if repo is None or not hasattr(repo, "list_unstarted"):
        return 0
    try:
        found = await repo.list_unstarted()
    except Exception as error:  # noqa: BLE001
        log.error("unstarted-reconcile: list_unstarted failed: %s", fault_trace(error))
        return 0
    if not end_old:
        _log_left_alone(len(found), UNSTARTED_LAST if last is None else last, log)
        return 0
    ended = 0
    for meeting_id, workload in found:
        try:
            if await _end(repo, runtime, meeting_id, workload):
                ended += 1
        except Exception as error:  # noqa: BLE001
            log.error("unstarted-reconcile failed for meeting %s: %s", meeting_id, fault_trace(error))
    if ended:
        log.warning("unstarted-reconcile: ended %d old `requested` rows with no session", ended)
    return ended


def _log_left_alone(count: int, last: dict, log: Any) -> None:
    """Once per change of the count, not once per tick."""
    if last.get("left") != count:
        last["left"] = count
        log.warning("unstarted-reconcile: %d old `requested` rows with no session were left alone "
                    "(RECONCILE_END_OLD_UNSTARTED is off)", count)


async def _end(repo: Any, runtime: Any, meeting_id: Any, workload: Optional[str]) -> bool:
    """Delete the row's workload, if it names one, and fail the row. False when it was no longer unstarted."""
    if workload and runtime is not None:
        try:
            await runtime.delete_workload(workload)
        except WorkloadUnknown:
            pass
    return await repo.fail_meeting(
        meeting_id=meeting_id, failure_stage="requested", unstarted_only=True, workload=workload,
        reason="the start ended before any bot existed") is not None
