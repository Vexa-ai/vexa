"""Any meeting hung before its end whose bot is gone is brought to an end.

The end is posted to the bot's own lifecycle callback, so persist, publish and webhook run as for an end the
bot reported. A quiet row is not evidence: the runtime is asked first.
"""
from __future__ import annotations

import time
from typing import Any, Awaitable, Callable, Optional

from vexa_meeting_api.bots.lifecycle.reconcile.stage import LIVENESS_GATED, failed_event, not_stored
from vexa_meeting_api.bots.lifecycle.runtime_time import RUNTIME_TIMESTAMP, runtime_stopped_at
from vexa_meeting_api.bots.lifecycle.reconcile.untracked import (
    UNTRACKED_SINCE,
    escalate_untracked_zombie,
    forget_tracked_again,
    untracked_window_elapsed,
)
from vexa_meeting_api.bots.lifecycle.reconcile.workload_probe import (
    log_workload_untracked,
    probe_bot_workload,
    teardown_verdict,
    workload_evidence,
)
from vexa_meeting_api.bots.lifecycle.status import dominant_completion_reason
from vexa_meeting_api.bots.spawn.ports import is_leaving
from vexa_meeting_api.machinery.infra.logs import fault_trace
from vexa_meeting_api.meeting.tables.statuses import PRE_ACTIVE_STATUSES


async def reconcile_stale_nonterminal_sweep(
    repo: Any,
    runtime: Optional[Any],
    post_lifecycle: Callable[[dict], Awaitable[Any]],
    *,
    stop_grace: float,
    active_grace: float,
    log: Any,
    preactive_grace: Optional[float] = None,
    untracked_grace: float = 600.0,
    untracked_since: Optional[dict] = None,
) -> int:
    """Run one sweep. Returns how many meetings were brought to an end.

    Three graces: ``stop_grace`` for a bot asked to leave, ``preactive_grace`` for one not yet in the meeting,
    ``active_grace`` for the rest. Never raises; one meeting's failure skips that meeting."""
    if repo is None or not hasattr(repo, "list_stale_nonterminal"):
        return 0
    try:
        stale = await repo.list_stale_nonterminal(
            stop_grace=stop_grace, active_grace=active_grace,
            preactive_grace=active_grace if preactive_grace is None else preactive_grace,
        )
    except Exception as error:  # noqa: BLE001
        log.error("nonterminal-reconcile: list_stale_nonterminal failed: %s", fault_trace(error))
        return 0
    reconciled = 0
    tracker = UNTRACKED_SINCE if untracked_since is None else untracked_since
    seen_untracked: set = set()
    now = time.monotonic()

    for meeting_id, status, session_uid, bot_container_id, stop_requested in stale:

        async def escalated(grace: float) -> bool:
            """Not known to the runtime for longer than ``grace``: failed with the evidence."""
            return untracked_window_elapsed(
                tracker, meeting_id, seen_untracked, grace=grace, now=now
            ) and await escalate_untracked_zombie(
                meeting_id, status, session_uid, bot_container_id, post_lifecycle,
                tracker, grace=grace, log=log, stop_requested=stop_requested,
            )

        probe_info = None
        # A bot its user stopped on its way in is meant to be gone, also when it was let in after the stop:
        # it is removed without a question.
        if status in LIVENESS_GATED and bot_container_id and not stop_requested:
            probe, probe_info = await probe_bot_workload(runtime, bot_container_id, log=log)
            if probe == "untracked":
                log_workload_untracked(meeting_id, status, bot_container_id)
                log.error(
                    "nonterminal-reconcile: runtime does not know workload %s for %s meeting %s — "
                    "NOT evidence the bot is gone; not reaping (waiting for runtime re-adoption / "
                    "the bot's own callback)",
                    bot_container_id, status, meeting_id,
                )
                if await escalated(untracked_grace):
                    reconciled += 1
                continue
            if probe != "gone":
                log.info("nonterminal-reconcile: skip live/unknown bot for meeting %s "
                         "(status %s, workload %s, probe=%s)",
                         meeting_id, status, bot_container_id, probe)
                continue

        # An ended meeting must never leave a live container behind: the workload goes first.
        verdict = await teardown_verdict(runtime, bot_container_id, meeting_id=meeting_id, log=log)
        if verdict != "confirmed":
            # A bot asked to leave has the short grace: where bots die with the runtime, every restart
            # starts the window again, and the long one might never end.
            grace = stop_grace if is_leaving(status, stop_requested) else untracked_grace
            if verdict == "untracked" and await escalated(grace):
                reconciled += 1
            continue

        event = _terminal_event(status, session_uid, bot_container_id, probe_info, stop_requested)
        try:
            result = await post_lifecycle(event)
            if not_stored(result):
                log.warning("nonterminal-reconcile could not store %s for meeting %s (status %s) → %s; "
                            "the next sweep tries again", event["status"], meeting_id, status, result)
                continue
            reconciled += 1
            log.info("nonterminal-reconcile %s meeting %s (status %s, session %s) → %s",
                     event["status"], meeting_id, status, session_uid, result)
        except Exception as error:  # noqa: BLE001
            log.error("nonterminal-reconcile failed for meeting %s (status %s): %s", meeting_id, status, fault_trace(error))

    forget_tracked_again(tracker, seen_untracked)
    return reconciled


def default_preactive_grace() -> float:
    """The shortest wait before a bot not yet admitted may be ended: the deployment's waiting-room budget as
    it is set now (``VEXA_LOBBY_BUDGET_S``; a caller's longer ``max_wait_for_admission`` is not counted) and a
    minute for its own last report. Shorter, the sweep would end bots
    that are still inside the time the service gave them."""
    from vexa_meeting_api.bots.spawn.request_options import lobby_budget_ms

    return lobby_budget_ms() / 1000.0 + 60.0


def _terminal_event(
    status: str,
    session_uid: str,
    bot_container_id: Optional[str],
    probe_info: Optional[dict],
    stop_requested: bool,
) -> dict[str, Any]:
    """``completed`` for a bot that was in the meeting; ``failed`` with the runtime's answer and the join
    evidence for one that was not. A user's stop is carried through either way, and so is the time the runtime
    saw the workload stop, when it gave one."""
    if status in PRE_ACTIVE_STATUSES:
        event = failed_event(
            session_uid=session_uid, status=status, stop_requested=stop_requested,
            reason=(f"{workload_evidence(bot_container_id, probe_info)}; "
                    f"reconciled to failed at {status} (never reached active)"),
        )
    else:
        event = {
            "connection_id": session_uid,
            "status": "completed",
            "completion_reason": dominant_completion_reason("left_alone", stop_requested=stop_requested),
        }
    if stop_requested:
        event["data"] = {"stop_requested": True}
    stopped_at = runtime_stopped_at(probe_info)
    if stopped_at is not None:
        event[RUNTIME_TIMESTAMP] = stopped_at
    return event
