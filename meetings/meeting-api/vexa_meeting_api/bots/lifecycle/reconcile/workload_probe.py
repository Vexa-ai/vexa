"""What the runtime says about a bot's workload: alive, gone, or not known to it.

"Not known" is never read as "gone": a runtime that lost its registry answers the same way as one whose
container vanished, and only the second means the bot left.
"""
from __future__ import annotations

from typing import Any, Optional

from vexa_meeting_api.bots.spawn.ports import WorkloadUnknown
from vexa_meeting_api.doors.outbound.runtime_fault import for_log
from vexa_meeting_api.machinery.infra.logs import log_event

ALIVE_WORKLOAD_STATES = frozenset({"starting", "running", "stopping"})
TERMINAL_WORKLOAD_STATES = frozenset({"destroyed", "failed", "exited", "crashed", "stopped", "error"})

#: The only words of the runtime's answer that may appear in a meeting's reason (runtime.v1's
#: RuntimeState and StopReason).
WORKLOAD_STATES = ("starting", "running", "stopping", "stopped", "destroyed")
STOP_REASONS = ("completed", "stopped", "idle_timeout", "failed", "oom", "start_failed", "max_lifetime")


async def probe_bot_workload(
    runtime: Optional[Any], bot_container_id: Optional[str], *, log: Any
) -> tuple[str, Optional[dict]]:
    """Ask the runtime whether the bot still runs. Returns ``(verdict, workload_info)``.

      * ``gone``       the runtime tracks the workload and reports a state that is not alive;
      * ``alive``      it is starting, running or stopping;
      * ``untracked``  the runtime does not know it;
      * ``unknown``    nobody to ask, or no answer.

    Only ``gone`` is evidence that the bot left."""
    if runtime is None or not bot_container_id or not hasattr(runtime, "get_workload"):
        return "unknown", None
    try:
        info = await runtime.get_workload(bot_container_id)
    except Exception:  # noqa: BLE001
        log.warning("nonterminal-reconcile: get_workload(%s) failed; not reaping", bot_container_id)
        return "unknown", None
    if info is None:
        return "untracked", None
    if info.get("state") in ALIVE_WORKLOAD_STATES:
        return "alive", info
    return "gone", info


async def teardown_verdict(
    runtime: Optional[Any], bot_container_id: Optional[str], *, meeting_id: Any, log: Any
) -> str:
    """Delete the workload and say how it went.

      * ``confirmed``  the runtime confirmed it, or there is no runtime or no workload to leave running;
      * ``untracked``  the runtime does not know it, so a container may still be live;
      * ``failed``     the call failed, and the next sweep asks again.

    A meeting is ended only on ``confirmed``."""
    if runtime is None or not bot_container_id:
        return "confirmed"
    try:
        await runtime.delete_workload(bot_container_id)
        return "confirmed"
    except WorkloadUnknown as e:
        log.error(
            "reconcile: runtime does not know workload %s for meeting %s — termination "
            "UNCONFIRMED, a live container may be orphaned; NOT advancing the meeting (%s)",
            bot_container_id, meeting_id, e,
        )
        log_orphan_kill_failed(meeting_id, bot_container_id, e, unconfirmed=True)
        return "untracked"
    except Exception as e:  # noqa: BLE001
        log_orphan_kill_failed(meeting_id, bot_container_id, e)
        return "failed"


def workload_evidence(bot_container_id: Optional[str], info: Optional[dict]) -> str:
    """The runtime's answer as the text of a meeting's reason: state, exit code, stop reason. It is stored
    on the row, so only the runtime's own words and a number go in."""
    if not bot_container_id:
        return "no workload recorded for this meeting"
    if not info:
        return f"workload {bot_container_id}: no runtime evidence (probe inconclusive)"
    state, stop_reason = info.get("state"), info.get("stopReason") or info.get("stop_reason")
    parts = [f"workload {bot_container_id} state={state if state in WORKLOAD_STATES else 'unknown'}"]
    code = info.get("exitCode", info.get("exit_code"))
    if isinstance(code, int):
        parts.append(f"exitCode={code}")
    if stop_reason in STOP_REASONS:
        parts.append(f"stopReason={stop_reason}")
    return " ".join(parts)


def log_orphan_kill_failed(meeting_id, workload_id, err, *, unconfirmed: bool = False) -> None:
    """``stop_reconcile_orphan_kill_failed``, or ``…_unconfirmed`` when the runtime does not know the workload."""
    try:
        log_event(
            "stop_reconcile_orphan_kill_unconfirmed" if unconfirmed
            else "stop_reconcile_orphan_kill_failed",
            audience="system",
            level="error" if unconfirmed else "warning",
            span="reconcile.stop",
            fields={"meeting_id": meeting_id, "workload_id": workload_id, **for_log(err)},
        )
    except Exception:  # noqa: BLE001 — a log line never stops a sweep
        pass


def log_workload_untracked(meeting_id, status, workload_id) -> None:
    """``meeting_workload_untracked``: the runtime does not know the workload of a meeting's live bot.
    Either it lost its registry or the container vanished outside it; both need someone to look."""
    try:
        log_event("meeting_workload_untracked", audience="system", level="error",
                  span="reconcile.liveness",
                  fields={"meeting_id": meeting_id, "status": status, "workload_id": workload_id})
    except Exception:  # noqa: BLE001
        pass
