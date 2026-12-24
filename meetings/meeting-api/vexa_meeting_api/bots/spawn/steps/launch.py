"""Name the workload on the meeting's row, then ask the runtime for it.

The row names the workload before the workload exists, so a stop and the sweeps can always reach it.
"""
from __future__ import annotations

import os
from typing import Any, Optional

from vexa_meeting_api.bots.spawn.ports import NO_ANSWER, MeetingRepo, not_started
from vexa_meeting_api.bots.spawn.steps.spawn_request import SpawnRequest
from vexa_meeting_api.bots.workloads import QuotaExceeded, RuntimeClient, SpawnFailed
from vexa_meeting_api.doors.outbound import runtime_fault
from vexa_meeting_api.machinery.infra.logs import log_event


async def bot_redis_url(repo: MeetingRepo, ask: SpawnRequest, *, session_uid: str, meeting_id: int,
                        token_sec: int) -> str:
    """The Redis URL the bot connects with: of a user defined for this session alone, where the deployment
    grants one. When that user cannot be defined the row fails and ``SpawnFailed`` is raised: the only
    other URL is the service's own."""
    if ask.redis_grant is None:
        return ask.redis_url or os.getenv("REDIS_URL", "redis://redis:6379/0")
    try:
        return await ask.redis_grant(session_uid, meeting_id, token_sec)
    except Exception as e:  # noqa: BLE001
        failed = SpawnFailed(kind=runtime_fault.CREDENTIAL, reference=f"mtg-{meeting_id}-{session_uid[:8]}")
        await _fail_row(repo, meeting_id, str(failed))
        _log_failed(ask.user_id, meeting_id, reason=str(failed), error=type(e).__name__)
        raise failed from e


#: The reason a row refused for the runtime's quota is failed with: the owner and the webhooks read it.
QUOTA_REFUSED = "the runtime has no room for another bot of this account now; ask again shortly"


async def launch_workload(repo: MeetingRepo, runtime: RuntimeClient, spec: dict, *,
                          meeting_id: int, user_id: int, fail_row: bool = True) -> tuple[dict, str]:
    """Create the bot's workload over runtime.v1. Returns the row and the workload's id.

    Each outcome leaves the row saying what happened:
      refused for quota    ``QuotaExceeded``; the row names no workload, and is failed unless
                           ``fail_row`` is off (a respawn, whose sweep fails the meeting in its own words)
      refused, or dead     ``SpawnFailed``; the row is failed with the reason, the workload deleted
      no answer            the row, its session and the workload id stay: the bot may still come up
      started              the row names the workload the runtime answered with
    """
    row = await _name_workload_on_row(repo, spec["workloadId"], meeting_id=meeting_id, user_id=user_id)
    try:
        result = await runtime.create_workload(spec)
        if result.get("state") in ("stopped", "destroyed"):   # whatever the client made of the answer
            raise SpawnFailed(reference=spec["workloadId"])
    except QuotaExceeded as e:
        await _on_quota_refused(repo, meeting_id=meeting_id, user_id=user_id, fail_row=fail_row)
        raise
    except SpawnFailed as e:
        await _on_refused(repo, runtime, spec["workloadId"], e, meeting_id=meeting_id, user_id=user_id)
        raise
    except Exception as e:  # noqa: BLE001 — no answer (timeout, dropped connection) is not a refusal
        await _on_no_answer(repo, runtime, spec["workloadId"], e, meeting_id=meeting_id, user_id=user_id)
        result = {}
    workload_id = result.get("workloadId") or result.get("name") or spec["workloadId"]
    if workload_id != spec["workloadId"]:
        row = await _record_runtime_id(repo, runtime, workload_id, meeting_id=meeting_id, user_id=user_id)
    return row, workload_id


async def _name_workload_on_row(repo: MeetingRepo, workload_id: str, *, meeting_id: int, user_id: int) -> dict:
    """A write that fails starts nothing."""
    try:
        return await repo.set_bot_container(meeting_id=meeting_id, bot_container_id=workload_id)
    except Exception as e:  # noqa: BLE001
        failed = SpawnFailed(kind=runtime_fault.NOT_WRITTEN, reference=workload_id)
        await _fail_row(repo, meeting_id, str(failed))
        _log_failed(user_id, meeting_id, reason=str(failed), error=type(e).__name__)
        raise failed from e


async def _on_quota_refused(repo: MeetingRepo, *, meeting_id: int, user_id: int, fail_row: bool) -> None:
    """No workload exists: the row fails now, so the meeting can be asked for again at once. Only a row
    still ``requested`` and not stopped meanwhile: a stop's own ending is not written over."""
    log_event(
        "bot_spawn_quota_exceeded", audience="user", level="warning",
        span="bots.create", user_id=user_id, meeting_id=str(meeting_id),
    )
    try:
        await repo.set_bot_container(meeting_id=meeting_id, bot_container_id=None)   # refused: none exists
    except Exception:  # noqa: BLE001 — the sweep asks the runtime about it instead
        pass
    if not fail_row:
        return
    try:
        await repo.fail_meeting(
            meeting_id=meeting_id, reason=QUOTA_REFUSED, failure_stage="requested",
            only_if=lambda status, data: status == "requested" and not (data or {}).get("stop_requested"))
    except Exception:  # noqa: BLE001 — failing the row is best-effort; never mask the refusal
        pass


async def _on_refused(repo: MeetingRepo, runtime: RuntimeClient, workload_id: str, error: SpawnFailed, *,
                      meeting_id: int, user_id: int) -> None:
    """The row fails now, by id, with the error's fixed sentence. The runtime refuses in the same words
    when its own call had no answer, so the workload is deleted all the same."""
    try:
        await repo.fail_meeting(meeting_id=meeting_id, reason=str(error), failure_stage="requested",
                                data=not_started(workload_id))
        _delete_left(repo, runtime, meeting_id, workload_id)
    except Exception as fail_err:  # noqa: BLE001 — failing the row is best-effort; never mask the spawn error
        log_event(
            "bot_spawn_fail_row_error", audience="system", level="error",
            span="bots.create", user_id=user_id, meeting_id=str(meeting_id),
            fields={"error": type(fail_err).__name__},
        )
    _log_failed(user_id, meeting_id, workload_id=workload_id, **runtime_fault.for_log(error))


async def _on_no_answer(repo: MeetingRepo, runtime: RuntimeClient, workload_id: str, error: Exception, *,
                        meeting_id: int, user_id: int) -> None:
    """The runtime may still start the workload, so the row, its session and the workload id stay: a bot
    that comes up reports in, and a stop can reach it. One that is never heard of is ended by the sweeps.

    When the runtime's own ``start_failed`` came before our timeout, it was a refusal after all: the row
    fails and ``SpawnFailed`` is raised.
    """
    log_event(
        "bot_spawn_outcome_unknown", audience="system", level="warning",
        span="bots.create", user_id=user_id, meeting_id=str(meeting_id),
        fields={"workload_id": workload_id, **runtime_fault.for_log(error)},
    )
    try:
        heard = await repo.note_start(bot_container_id=workload_id, heard=NO_ANSWER)
    except Exception as note_err:  # noqa: BLE001 — the sweep ends the row later
        heard = None
        log_event("bot_spawn_note_failed", audience="system", level="warning", span="bots.create",
                  user_id=user_id, meeting_id=str(meeting_id), fields={"error": type(note_err).__name__})
    if heard is not None and heard["both"]:
        failed = SpawnFailed(reference=workload_id)
        await _fail_row(repo, meeting_id, str(failed))
        _delete_left(repo, runtime, meeting_id, workload_id)
        _log_failed(user_id, meeting_id, reason=str(failed), error=type(error).__name__)
        raise failed from error


async def _record_runtime_id(repo: MeetingRepo, runtime: RuntimeClient, workload_id: str, *,
                             meeting_id: int, user_id: int) -> dict:
    """Write the id the runtime chose. The workload runs by now, so a write that fails deletes it: no
    row would name it."""
    try:
        return await repo.set_bot_container(meeting_id=meeting_id, bot_container_id=workload_id)
    except Exception as e:  # noqa: BLE001
        try:
            await runtime.delete_workload(workload_id)
        except Exception as teardown_err:  # noqa: BLE001 — teardown is best-effort, never masks the cause
            log_event(
                "bot_spawn_orphan_teardown_failed", audience="system", level="error",
                span="bots.create", user_id=user_id, meeting_id=str(meeting_id),
                fields={"workload_id": workload_id, **runtime_fault.for_log(teardown_err)},
            )
        log_event(
            "bot_spawn_post_spawn_db_failed", audience="system", level="error",
            span="bots.create", user_id=user_id, meeting_id=str(meeting_id),
            fields={"workload_id": workload_id, "error": type(e).__name__},
        )
        raise SpawnFailed(kind=runtime_fault.NOT_RECORDED, reference=workload_id) from e


async def _fail_row(repo: MeetingRepo, meeting_id: int, reason: str) -> None:
    try:
        await repo.fail_meeting(meeting_id=meeting_id, reason=reason, failure_stage="requested")
    except Exception:  # noqa: BLE001 — failing the row is best-effort; never mask the cause
        pass


def _delete_left(repo: MeetingRepo, runtime: RuntimeClient, meeting_id: int, workload_id: Optional[str]) -> None:
    from vexa_meeting_api.bots.lifecycle.stop.router import spawn_delete_left

    spawn_delete_left(repo, runtime, {meeting_id: workload_id})


def _log_failed(user_id: int, meeting_id: int, **fields: Any) -> None:
    log_event("bot_spawn_failed", audience="system", level="error", span="bots.create",
              user_id=user_id, meeting_id=str(meeting_id), fields=fields)
