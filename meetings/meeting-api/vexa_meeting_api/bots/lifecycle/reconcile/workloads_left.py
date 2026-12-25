"""Workloads a new start could not delete together with the meetings it ended: delete them now."""
from __future__ import annotations

from typing import Any

from vexa_meeting_api.bots.spawn.ports import WORKLOAD_LEFT, WorkloadUnknown


async def workloads_left_sweep(repo: Any, runtime: Any, *, log: Any) -> int:
    """Delete every workload marked ``WORKLOAD_LEFT``. Returns how many are gone.

    One the runtime does not know is gone. While the runtime does not answer, the next tick asks again."""
    if runtime is None or not hasattr(repo, "list_workloads_left"):
        return 0
    try:
        left = await repo.list_workloads_left()
    except Exception as e:  # noqa: BLE001
        log.error("workloads-left: list failed: %s", type(e).__name__)
        return 0
    gone = 0
    for meeting_id, workload in left:
        try:
            try:
                await runtime.delete_workload(workload)
            except WorkloadUnknown:
                pass
            await repo.merge_meeting_data(meeting_id, {WORKLOAD_LEFT: None}, quiet=True)
            gone += 1
        except Exception as e:  # noqa: BLE001
            log.error("workloads-left: workload of meeting %s is not deleted yet: %s", meeting_id, type(e).__name__)
    return gone
