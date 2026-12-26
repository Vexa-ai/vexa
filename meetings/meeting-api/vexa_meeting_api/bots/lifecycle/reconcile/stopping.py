"""A meeting left in ``stopping`` past its grace: remove the bot's workload, then complete it.

A stop only asks the bot to leave. A bot that missed the message would stay in the room for ever, so this
sweep makes sure it is gone. The end is driven through the bot's own lifecycle callback, so it is persisted,
published and notified exactly as an end the bot reported itself.
"""
from __future__ import annotations

from typing import Any, Awaitable, Callable, Optional

from vexa_meeting_api.bots.lifecycle.reconcile.stage import not_stored
from vexa_meeting_api.bots.lifecycle.reconcile.workload_probe import teardown_verdict
from vexa_meeting_api.machinery.infra.logs import fault_trace


async def reconcile_stale_stopping_sweep(
    repo: Any,
    runtime: Optional[Any],
    post_lifecycle: Callable[[dict], Awaitable[Any]],
    *,
    stop_grace: float,
    log: Any,
) -> int:
    """Run one sweep. Returns how many stale ``stopping`` meetings were completed. A failed read of the rows is
    logged and ends only this sweep: the sweeps after it in the pass still run."""
    reconciled = 0
    try:
        stale = await repo.list_stale_stopping(older_than_seconds=stop_grace)
    except Exception:  # noqa: BLE001
        log.exception("stop-reconcile could not list the stopping meetings")
        return 0
    for meeting_id, session_uid, bot_container_id in stale:
        # Without the runtime's word the bot may still be in the room: the row stays `stopping` and the
        # next sweep asks again. The bounded wait for an unknown workload is nonterminal.py's.
        if await teardown_verdict(runtime, bot_container_id, meeting_id=meeting_id, log=log) != "confirmed":
            continue
        try:
            status = await post_lifecycle(
                {"connection_id": session_uid, "status": "completed", "completion_reason": "stopped"}
            )
            if not_stored(status):
                log.warning("stop-reconcile could not store the end of meeting %s (session %s) → %s; "
                            "the next sweep tries again", meeting_id, session_uid, status)
                continue
            reconciled += 1
            log.info("stop-reconcile completed stuck meeting %s (session %s) → %s",
                     meeting_id, session_uid, status)
        except Exception as error:  # noqa: BLE001
            log.error("stop-reconcile completion failed for meeting %s: %s", meeting_id, fault_trace(error))
    return reconciled
