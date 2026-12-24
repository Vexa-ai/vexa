"""Count the start against the account's ceiling and write its row, or queue the request when no seat is free.

Duplicate check, ceiling and insert are one transaction under the account's lock, so two requests at
once cannot both take the last seat or both start the same meeting.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Optional

from vexa_meeting_api.bots.spawn import admission, admission_queue
from vexa_meeting_api.bots.spawn.errors import MaxBotsExceeded
from vexa_meeting_api.bots.spawn.planned_claim import claim_window
from vexa_meeting_api.bots.spawn.ports import WORKLOAD_LEFT, MeetingRepo
from vexa_meeting_api.bots.spawn.request_options import lobby_budget_ms
from vexa_meeting_api.bots.spawn.steps.meeting_row import RunFacts, continued_row, new_row, respawned_row
from vexa_meeting_api.bots.spawn.steps.response import meeting_response
from vexa_meeting_api.bots.spawn.steps.spawn_request import SpawnRequest, may_queue
from vexa_meeting_api.bots.workloads import RuntimeClient
from vexa_meeting_api.machinery.infra.logs import log_event

# Keys of a start's ``data`` that belong to a launch, not to a request still waiting for one.
LAUNCH_KEYS = ("service_authority", "bot_hot", "bot_hot_used", "meet_respawn", "leave_times", "outbound_events")


@dataclass(frozen=True)
class Seat:
    row: dict               # the meeting's row; of a queued request, its answer to the caller
    queued: bool = False


async def seat_cap(repo: MeetingRepo, ask: SpawnRequest, bot_context: Any) -> Optional[int]:
    """The cap this start counts against: the caller's, or the ceiling identity's bot limits set.

    A queued start is counted against the account's cap as it is now, never the one it was queued under;
    ``AdmissionUnavailable`` when that cannot be read, which keeps it queued.
    """
    asked = ask.max_concurrent
    if ask.admit_queued is not None:
        asked = admission_queue.account_cap(bot_context)
        if asked is None:
            raise admission.AdmissionUnavailable("the account's bot cap is unavailable; still queued")
    return (await admission.admit(bot_context, asked, user_id=ask.user_id, repo=repo)).cap


async def take_seat(repo: MeetingRepo, runtime: RuntimeClient, ask: SpawnRequest, facts: RunFacts, *,
                    session_uid: str, stored_url: Optional[str], cap: Optional[int], reused: Optional[dict],
                    account_full: bool, bot_context: Any) -> Seat:
    """Write the row the bot runs on. ``account_full``: the operator's authority already said there is no
    seat. With none free, ``MaxBotsExceeded``, or a queued request where the caller may wait."""
    data = new_row(ask, facts, stored_url) if ask.respawn_of is None and reused is None else {}
    claim = {} if ask.for_plan else claim_window(
        (ask.automatic_leave or {}).get("waitingRoomTimeout"), lobby_budget_ms())
    try:
        if ask.respawn_of is not None:      # already one of the person's bots: not counted again
            await repo.merge_meeting_data(ask.respawn_of["id"], respawned_row(ask, facts, ask.respawn_of))
            row = ask.respawn_of
        elif reused is not None:
            row = await repo.reopen_meeting(
                meeting_id=reused["id"], user_id=ask.user_id, max_concurrent=cap,
                data_patch=continued_row(ask, facts, reused), session_uid=session_uid)
        elif account_full:
            raise MaxBotsExceeded(ask.user_id, cap)
        elif ask.admit_queued is not None:
            row = await _admit(repo, ask, data, session_uid=session_uid, cap=cap)
        else:
            row = await repo.create_meeting_guarded(
                user_id=ask.user_id, platform=ask.platform, native_meeting_id=ask.native_meeting_id,
                data=data, max_concurrent=cap, session_uid=session_uid, **claim)
    except MaxBotsExceeded:
        if reused is None and may_queue(ask, bot_context):
            return Seat(await _queue(repo, ask, data, cap=cap, claim=claim), queued=True)
        log_event("bot_spawn_max_bots_exceeded", audience="user", level="warning", span="bots.create",
                  user_id=ask.user_id, fields={"cap": cap})
        raise
    _delete_stale_workloads(repo, runtime, row, user_id=ask.user_id)
    if reused is None and ask.respawn_of is None and ask.transcript_stream_purge is not None:
        await _start_on_empty_stream(ask.transcript_stream_purge, row["id"], user_id=ask.user_id)
    return Seat(row)


async def _admit(repo: MeetingRepo, ask: SpawnRequest, data: dict, *, session_uid: str, cap: Optional[int]) -> dict:
    """Move the queued row that got its seat to ``requested``. It stays in the workspace it is in now: the owner may
    have moved it while it waited."""
    entry = (ask.admit_queued.get("data") or {}).get(admission_queue.INFO_KEY) or {}
    admitted_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    return await repo.admit_queued(
        meeting_id=ask.admit_queued["id"], user_id=ask.user_id, max_concurrent=cap, session_uid=session_uid,
        data_patch={
            **{k: v for k, v in data.items() if k != "workspace_id"},
            admission_queue.REQUEST_KEY: None,
            admission_queue.INFO_KEY: {**entry, "admitted_at": admitted_at},
        })


async def _queue(repo: MeetingRepo, ask: SpawnRequest, data: dict, *, cap: Optional[int], claim: dict) -> dict:
    """Write the start as a ``queued`` row holding what it takes to run it again, and answer it. Over the
    account's queue limit: ``MaxBotsExceeded``."""
    now = datetime.now(timezone.utc)
    waiting = {k: v for k, v in data.items() if k not in LAUNCH_KEYS}
    waiting[admission_queue.INFO_KEY] = admission_queue.entry_info(now)
    waiting[admission_queue.REQUEST_KEY] = admission_queue.replay_of({
        **{field: getattr(ask, field) for field in admission_queue.REPLAY_FIELDS},
        "voice_agent_enabled": ask.voice_agent_enabled or None})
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


def _delete_stale_workloads(repo: MeetingRepo, runtime: RuntimeClient, row: dict, *, user_id: int) -> None:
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


async def _start_on_empty_stream(purge: Callable[[int], Awaitable[None]], meeting_id: int, *,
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
