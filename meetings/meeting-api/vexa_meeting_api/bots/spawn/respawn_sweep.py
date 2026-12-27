"""Start the next pod for every meeting whose respawn is due.

Runs on one replica at a time, every `MEET_RESPAWN_INTERVAL_S`. A row is marked `spawning` before its spawn,
so a slow spawn is never doubled by the next tick. The mark is written only on a block that is as it was read:
when the replica's lock is lost and two passes run beside each other, one of them gets the meeting.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Mapping, Optional

from vexa_meeting_api.bots.lifecycle.meet_respawn.block import (
    EXHAUSTED, KEY, PENDING, PRE_LOBBY_STATUSES, RUNNING, SPAWN_FIELDS, SPAWNING, now_utc, parse_time, tried_nodes,
)
from vexa_meeting_api.bots.lifecycle.meet_respawn.decision import REFUSED_COMPLETION_REASON, write_block
from vexa_meeting_api.bots.spawn.errors import MaxBotsExceeded, MeetingStopped
from vexa_meeting_api.bots.spawn.request_bot import request_bot
from vexa_meeting_api.bots.workloads.errors import QuotaExceeded, SpawnFailed
from vexa_meeting_api.doors.outbound.stored_text import RESPAWN_HEADS
from vexa_meeting_api.machinery.infra.logs import log_event


class EveryAccountBusy(Exception):
    """There are bot accounts this pod may join as, and each is in as many meetings as it may be."""


async def respawn_due(
    repo: Any,
    runtime: Any,
    *,
    authority: Any = None,
    token_secret: Optional[str] = None,
    redis_url: Optional[str] = None,
    redis_grant: Any = None,
    resolve_account: Any = None,
    now: Optional[datetime] = None,
) -> int:
    """Start the next pod for every due meeting. Returns how many were started.

    `resolve_account(row)` answers the company bot account a signed-in pod joins as, None when there is
    none, and raises ``EveryAccountBusy`` when none is free; the pod then joins as a guest.
    """
    lister = getattr(repo, "list_meet_respawns", None)
    if lister is None:
        return 0
    now = now or now_utc()
    started = 0
    for item in await lister():
        row = await _claim(repo, item, now)
        if row is None:
            continue
        block = row["data"][KEY]
        pod = len(block.get("attempts") or []) + 1
        account = None
        if block.get("signed_in_pod"):
            account, block = await _take_account(repo, row, block, resolve_account, pod)
            if block is None:
                continue
        try:
            await _spawn_pod(repo, runtime, row, block, account, authority=authority, token_secret=token_secret,
                             redis_url=redis_url, redis_grant=redis_grant)
        except MeetingStopped:
            continue    # the spawn ended it as stopped
        except Exception as e:  # noqa: BLE001  the spawn already failed the row where it could
            await _fail_unstartable(repo, row, block, pod, e)
            continue
        await _mark_running(repo, row, block)
        started += 1
        log_event("meet_respawn_started", audience="user", span="meetings.meet_respawn",
                  meeting_id=str(row["id"]), fields={"pod": pod, "avoid_nodes": tried_nodes(block)})
    return started


async def _claim(repo: Any, item: Mapping[str, Any], now: datetime) -> Optional[Mapping[str, Any]]:
    """The row, once it is marked `spawning`; None when nothing is due on it any more, or another pass has it."""
    listed = item.get("block") or {}
    due = parse_time(listed.get("next_at"))
    if listed.get("state") != PENDING or due is None or due > now:
        return None
    row = await repo.get_meeting(item["id"])
    if not row or row.get("status") not in PRE_LOBBY_STATUSES:
        return None
    block = (row.get("data") or {}).get(KEY) or {}
    if block.get("state") != PENDING:
        return None
    return row if await write_block(repo, row["id"], {**block, "state": SPAWNING}, instead_of=block) else None


async def _take_account(repo: Any, row: Mapping[str, Any], block: Mapping[str, Any], resolve_account: Any,
                        pod: int) -> tuple[Any, Optional[Mapping[str, Any]]]:
    """A free company bot account for the pod, or None and a block recorded as a guest's (`pool_busy`, or
    `no_account` when there is none to wait for).

    A meeting that could still be tried as a guest is not failed because every account is busy or the account
    store cannot answer. The block is None when its change could not be recorded: a guest counted as signed-in
    would end the meeting too early.
    """
    account, why = None, "no_account"
    try:
        account = await resolve_account(row) if resolve_account is not None else None
    except EveryAccountBusy:
        why = "pool_busy"
    except Exception as e:  # noqa: BLE001
        log_event("meet_respawn_account_error", audience="system", level="error",
                  span="meetings.meet_respawn", meeting_id=str(row["id"]),
                  fields={"pod": pod, "error": type(e).__name__})
    before = {k: v for k, v in block.items() if k not in ("pool_busy", "no_account")}
    if account is not None and before == block:
        return account, block
    block = before if account is not None else {**before, "signed_in_pod": False, why: True}
    if not await write_block(repo, row["id"], {**block, "state": SPAWNING}):
        return None, None
    if account is None:
        log_event(f"meet_respawn_{why}_as_guest", audience="user", level="warning",
                  span="meetings.meet_respawn", meeting_id=str(row["id"]), fields={"pod": pod})
    return account, block


async def _spawn_pod(repo: Any, runtime: Any, row: Mapping[str, Any], block: Mapping[str, Any], account: Any,
                     **credentials: Any) -> None:
    """A new session and workload on the same meeting, preferring a node no earlier pod ran on."""
    data, spawn = row.get("data") or {}, block.get("spawn") or {}
    await request_bot(
        repo, runtime,
        user_id=row["user_id"],
        platform=row["platform"],
        native_meeting_id=row["native_meeting_id"],
        meeting_url=data.get("constructed_meeting_url"),
        recording_enabled=bool(data.get("recording_enabled", False)),
        transcribe_enabled=bool(data.get("transcribe_enabled", True)),
        voice_agent_enabled=data.get("voice_agent_enabled") is True,
        respawn_of=row,
        bot_account=account,
        avoid_nodes=tried_nodes(block) or None,
        **credentials,
        **{k: spawn[k] for k in SPAWN_FIELDS if k in spawn},
    )


async def _fail_unstartable(repo: Any, row: Mapping[str, Any], block: Mapping[str, Any], pod: int,
                            error: Exception) -> None:
    """The next bot could not start: fail the meeting, if it is still before the waiting room, with its last
    attempt's reason. Only a refusal with a sentence of its own is told in its own words."""
    told = (str(error)[:200] if isinstance(error, (SpawnFailed, QuotaExceeded, MaxBotsExceeded))
            else "an internal error")
    log_event("meet_respawn_spawn_failed", audience="user", level="error",
              span="meetings.meet_respawn", meeting_id=str(row["id"]),
              fields={"pod": pod, "error": type(error).__name__, "detail": told})
    fresh = await repo.get_meeting(row["id"])
    if not fresh or fresh.get("status") not in PRE_LOBBY_STATUSES:
        return
    last = (block.get("attempts") or [{}])[-1]
    was_refused = not isinstance(last, Mapping) or last.get("refused") is not False
    head = RESPAWN_HEADS[0] if was_refused else RESPAWN_HEADS[1]
    await repo.fail_meeting(
        meeting_id=row["id"],
        reason=f"{head}; the next bot could not start: {told}",
        failure_stage="joining",
        completion_reason=REFUSED_COMPLETION_REASON if was_refused else "join_failure",
        data={KEY: {**block, "state": EXHAUSTED}},
    )


async def _mark_running(repo: Any, row: Mapping[str, Any], block: Mapping[str, Any]) -> None:
    """`spawning` to `running`, unless the new bot's own report already moved the block."""
    fresh = await repo.get_meeting(row["id"])
    now_block = ((fresh or {}).get("data") or {}).get(KEY) or block
    if now_block.get("state") == SPAWNING:
        await write_block(repo, row["id"],
                          {**{k: v for k, v in now_block.items() if k != "next_at"}, "state": RUNNING})
