"""A stop that lands while the bot is being started wins: no bot is left in a meeting the user ended.

Two checks around the launch. The first avoids creating a workload at all. The second closes the race,
because each side writes its own fact before it reads the other's:

    start:  write bot_container_id, create the workload  ->  read stop_requested
    stop:   write stop_requested                         ->  read bot_container_id

In any order at least one side sees the other and deletes the workload. A check of the status alone is
not enough: a stop of a meeting that is not active yet does not change it.
"""
from __future__ import annotations

from typing import Any, Optional

from vexa_meeting_api.bots.spawn.errors import MeetingStopped
from vexa_meeting_api.bots.spawn.ports import MeetingRepo
from vexa_meeting_api.bots.workloads import RuntimeClient, WorkloadUnknown
from vexa_meeting_api.doors.outbound import runtime_fault
from vexa_meeting_api.machinery.infra.logs import log_event


def _stopped_detail(meeting_id: Any) -> str:
    """The 409 a spawn fenced by a racing stop answers with. Outward-facing: it says the stop won
    and names the one action that works."""
    return (
        f"meeting {meeting_id} was stopped while the bot was being started, so no bot was "
        f"started — POST /bots again to start a new one"
    )


async def _stop_requested_on(repo: MeetingRepo, meeting_id: Any) -> bool:
    """This row's CURRENT user-stop flag, read fresh from the store.

    Deliberately not served from the row dict the spawn already holds: the whole point is to see a
    write that landed after it. Best-effort against a repo that predates ``get_meeting`` — an older
    ``MeetingRepo`` implementation simply keeps the pre-fence behaviour, backstopped by the
    post-spawn interlock, rather than raising AttributeError through a spawn."""
    getter = getattr(repo, "get_meeting", None)
    if getter is None:
        return False
    try:
        row = await getter(meeting_id)
    except Exception:  # noqa: BLE001 — a read failure must never fail a spawn; the interlock backstops
        return False
    return bool(((row or {}).get("data") or {}).get("stop_requested"))


async def _end_as_stopped(
    repo: MeetingRepo, meeting_id: Any, status: Optional[str], *,
    fenced_before_spawn: bool = False,
) -> None:
    """Land a stop-fenced row on its truthful terminal: ``failed`` / ``stopped``.

    ``failed`` and not ``completed`` because the bot never reached the meeting, and ``completed`` is
    reachable only from ACTIVE — writing it here would launder a never-admitted bot into a served
    visit, which is precisely #807. The reason is the user's (``stopped``), so
    ``lifecycle.occurrence`` reads the row as USER_STOPPED and the calendar never re-dispatches the
    occurrence. Best-effort: the reconcile sweep is the backstop, and a failure here must not mask
    the 409 the caller is about to receive."""
    try:
        await repo.fail_meeting(
            meeting_id=meeting_id,
            reason=(
                "stopped by the user before the bot workload was created"
                if fenced_before_spawn
                else "stopped by the user while the bot workload was being created"
            ),
            failure_stage=status if status in ("requested", "joining", "awaiting_admission") else "requested",
            completion_reason="stopped",
            data={"stop_requested": True},
        )
    except Exception as e:  # noqa: BLE001 — reconcile backstops; never mask the stop verdict
        log_event("bot_spawn_stop_terminalize_failed", audience="system", level="error",
                  span="bots.create", meeting_id=str(meeting_id), fields={"error": str(e)})


async def refuse_if_stopped(repo: MeetingRepo, meeting_id: Any, status: Optional[str], *, user_id: int) -> None:
    """Before the workload: read the stop flag from the store, never from the row in hand. When it is
    set, end the row as stopped and raise ``MeetingStopped``: no workload is created."""
    if await _stop_requested_on(repo, meeting_id):
        await _end_as_stopped(repo, meeting_id, status, fenced_before_spawn=True)
        log_event("bot_spawn_fenced_by_stop", audience="user", level="warning",
                  span="bots.create", user_id=user_id, meeting_id=str(meeting_id),
                  fields={"phase": "before_workload_create"})
        raise MeetingStopped(_stopped_detail(meeting_id))


async def tear_down_if_stopped(repo: MeetingRepo, runtime: RuntimeClient, meeting_id: Any, *,
                               session_uid: str, workload_id: str, user_id: int) -> None:
    """After the workload: when its meeting is stopped, stopping or ended, delete the workload. When the
    user asked for the stop, end the row too and raise ``MeetingStopped``."""
    raced = await repo.get_lifecycle_state_by_session(session_uid=session_uid)
    raced_status = (raced or {}).get("status")
    raced_stop = bool(((raced or {}).get("data") or {}).get("stop_requested"))
    if raced_stop or raced_status in ("stopping", "completed", "failed"):
        torn_down = True
        try:
            await runtime.delete_workload(workload_id)
            log_event("bot_spawn_raced_stop_torn_down", audience="system", level="warning",
                      span="bots.create", user_id=user_id, meeting_id=str(meeting_id),
                      fields={"workload_id": workload_id, "raced_status": raced_status,
                              "stop_requested": raced_stop})
        except Exception as teardown_err:  # noqa: BLE001 — teardown is best-effort, never masks the spawn
            torn_down = isinstance(teardown_err, WorkloadUnknown)
            log_event("bot_spawn_raced_stop_teardown_failed", audience="system", level="error",
                      span="bots.create", user_id=user_id, meeting_id=str(meeting_id),
                      fields={"workload_id": workload_id, **runtime_fault.for_log(teardown_err)})
        if raced_stop:
            # The run is over before it began, and the row must SAY SO now rather than sit
            # non-terminal until a reaper guesses. Truthfully: `failed` (the FSM's only legal
            # pre-active terminal) with the user's own reason. While its workload may still run, the row
            # keeps it, and the sweep deletes the one and ends the other.
            if torn_down:
                await _end_as_stopped(repo, meeting_id, raced_status)
            raise MeetingStopped(_stopped_detail(meeting_id))
