"""Take a seat for a new meeting, or queue the request when the account has none free.

Duplicate check, ceiling and insert are one transaction under the account's lock, so two requests at
once cannot both take the last seat or both start the same meeting.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Awaitable, Callable, Optional

from vexa_meeting_api.bots.spawn import admission_queue
from vexa_meeting_api.bots.spawn.errors import MaxBotsExceeded
from vexa_meeting_api.bots.spawn.ports import WORKLOAD_LEFT, MeetingRepo
from vexa_meeting_api.bots.spawn.steps.response import meeting_response
from vexa_meeting_api.bots.spawn.steps.spawn_request import SpawnRequest
from vexa_meeting_api.bots.workloads import RuntimeClient
from vexa_meeting_api.machinery.infra.logs import log_event

# Keys of a start's ``data`` that belong to a launch, not to a request still waiting for one.
LAUNCH_KEYS = ("service_authority", "bot_hot", "bot_hot_used", "meet_respawn")


async def take_seat(repo: MeetingRepo, ask: SpawnRequest, data: dict, *, session_uid: str,
                    cap: Optional[int], claim: dict) -> dict:
    """Write the row of a new meeting, or move the queued row that got its seat to ``requested``."""
    if ask.admit_queued is None:
        return await repo.create_meeting_guarded(
            user_id=ask.user_id, platform=ask.platform, native_meeting_id=ask.native_meeting_id,
            data=data, max_concurrent=cap, session_uid=session_uid, **claim)
    entry = (ask.admit_queued.get("data") or {}).get(admission_queue.INFO_KEY) or {}
    admitted_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    return await repo.admit_queued(
        meeting_id=ask.admit_queued["id"], user_id=ask.user_id, max_concurrent=cap, session_uid=session_uid,
        data_patch={
            **data,
            admission_queue.REQUEST_KEY: None,
            admission_queue.INFO_KEY: {**entry, "admitted_at": admitted_at},
        })


async def queue_request(repo: MeetingRepo, ask: SpawnRequest, data: dict, *, cap: Optional[int],
                        replay: dict, claim: dict) -> dict:
    """Write the start as a ``queued`` row holding what it takes to run it again, and answer it. Over the
    account's queue limit: ``MaxBotsExceeded``."""
    now = datetime.now(timezone.utc)
    waiting = {k: v for k, v in data.items() if k not in LAUNCH_KEYS}
    waiting[admission_queue.INFO_KEY] = admission_queue.entry_info(now)
    waiting[admission_queue.REQUEST_KEY] = replay
    limit = admission_queue.max_queued_per_account()
    try:
        row = await repo.create_meeting_queued(
            user_id=ask.user_id, platform=ask.platform, native_meeting_id=ask.native_meeting_id,
            data=waiting, max_queued=limit, **claim)
    except MaxBotsExceeded:
        log_event("bot_admission_queue_full", audience="user", level="warning", span="bots.create",
                  user_id=ask.user_id, fields={"max_queued": limit})
        raise
    row.pop("ended_stale", None)
    log_event("bot_admission_queued", audience="user", span="bots.create", user_id=ask.user_id,
              meeting_id=str(row["id"]), fields={"cap": cap})
    response = meeting_response(row)
    response["data"][admission_queue.INFO_KEY] = await admission_queue.describe(repo, row, now)
    return response


def delete_stale_workloads(repo: MeetingRepo, runtime: RuntimeClient, row: dict, *, user_id: int) -> None:
    """The write may have ended older rows of this room that no bot ever joined: delete the workloads
    they left behind."""
    from vexa_meeting_api.bots.lifecycle.stop.router import spawn_delete_left

    if ended := row.pop("ended_stale", None):
        log_event(
            "bot_spawn_ended_stale_rows", audience="user", span="bots.create", user_id=user_id,
            meeting_id=str(row["id"]), fields={"ended": [r["id"] for r in ended]},
        )
        spawn_delete_left(repo, runtime, {
            r["id"]: r["data"][WORKLOAD_LEFT] for r in ended if WORKLOAD_LEFT in r["data"]})


async def start_on_empty_stream(purge: Callable[[int], Awaitable[None]], meeting_id: int, *,
                                user_id: int) -> None:
    """Purge the transcript stream of a new row: when the database was restored without Redis, a row id
    can come again, and the meeting would show an earlier one's end before its first word."""
    try:
        await purge(meeting_id)
    except Exception as e:  # noqa: BLE001 — best-effort; never fail the start on a purge error
        log_event(
            "bot_spawn_stream_purge_failed", audience="system", level="warning",
            span="bots.create", user_id=user_id,
            fields={"meeting_id": meeting_id, "error": str(e)},
        )
