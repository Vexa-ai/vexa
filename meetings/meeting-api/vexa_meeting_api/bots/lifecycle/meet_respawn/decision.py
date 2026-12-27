"""A guest bot's end before the waiting room: is it the meeting's end, or does a new pod follow?

While a pod follows, the bot's terminal is not applied: the meeting stays `joining` and nobody is told it
failed. A refusal sticks to a pod, not to a knock: one was seen to hold for all ten knocks of a bot while the
same person's next bot got in on its second. So the next attempt is a new pod.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Mapping, Optional

from vexa_meeting_api.bots.lifecycle.meet_respawn.block import (  # noqa: F401  bots/spawn reads the block's names from here
    CANCELLED, ENDED, EXHAUSTED, KEY, OPEN_STATES, PENDING, PLATFORM, PRE_LOBBY_STATUSES, RUNNING, SPAWN_FIELDS,
    SPAWNING, WAITING_STATES, bot_not_heard, initial_block, iso, next_is_due, now_utc, parse_time, qualifies,
    retired_workload, tried_nodes, waiting_on_respawn,
)
from vexa_meeting_api.bots.lifecycle.meet_respawn.policy import (  # noqa: F401  bots/spawn reads the policy's names from here
    FAIL, GUEST_RETRY, POLICY_KEY, RETRY_SIGNED_IN, Policy, env_policy, guest_failure_rule, launch_policy, policy,
    rule_of,
)
from vexa_meeting_api.machinery.infra.logs import log_event

REFUSAL_MARKER = "google_meet_join_refused"
#: The completion reason a meeting lands on when Meet refused every pod.
REFUSED_COMPLETION_REASON = "platform_join_refused"
#: The head of a meeting's failure reason when its signed-in retry found no free company bot account.
POOL_BUSY_REASON = "no free signed-in bot account (every company bot account is in another meeting)"
#: The same when there is no account to wait for: none is saved, usable or readable.
NO_ACCOUNT_REASON = "no signed-in bot account is available"
#: Completion reasons no new pod can change: the user stopped it, or the request itself is invalid.
NOT_RETRIED = frozenset({"stopped", "validation_error"})


async def on_bot_terminal(repo: Any, body: Mapping[str, Any], *, now: Optional[datetime] = None) -> Optional[dict]:
    """Decide what a bot's terminal callback means for its meeting.

    Returns the updated block when a new pod is scheduled: the caller acknowledges the callback without
    applying the terminal. Returns None when the terminal applies as usual, after recording a final attempt
    on the block where there is one. Any failure here returns None too.
    """
    if body.get("status") not in ("failed", "completed"):
        return None
    refused = is_meet_refusal(body)
    session_uid = body.get("connection_id")
    row = await _meeting_of_session(repo, session_uid)
    if not row:
        return None
    block = (row.get("data") or {}).get(KEY)
    if _already_scheduled_for(block, session_uid):
        return dict(block)
    if not (refused or is_pre_lobby_dead_end(body)) or not _eligible(row, block, session_uid):
        await _close(repo, row, block, session_uid, body)
        return None

    now = now or now_utc()
    attempt = _attempt(row, block, body, refused=refused, at=now)
    attempts = [*list(block.get("attempts") or []), attempt]
    pod_next = len(attempts) + 1
    pol, rule = launch_policy(row.get("data")), guest_failure_rule(block)
    next_signed_in = rule == RETRY_SIGNED_IN
    delay = pol.delay_before(pod_next)
    new_block = {**block, "attempts": attempts}

    if _last_pod(block, rule, pol, pod_next, now=now, delay=delay):
        _name_the_missing_account(block, body)
        new_block.update(state=EXHAUSTED)
        new_block.pop("next_at", None)
        await write_block(repo, row["id"], new_block)
        log_event("meet_respawn_exhausted", audience="user", level="warning", span="lifecycle.callback",
                  meeting_id=str(row["id"]), fields={"pods": len(attempts), "node": attempt["node"],
                                                      "rule": rule, "signed_in": attempt["signed_in"]})
        return None

    if next_signed_in:
        delay = 0.0     # no wait buys a signed-in bot anything: it starts on the sweep's next tick
    new_block.update(state=PENDING, next_at=iso(now + timedelta(seconds=delay)), signed_in_pod=next_signed_in)
    if not await write_block(repo, row["id"], new_block):
        return None     # not recorded: apply the terminal, never leave the meeting on a retry nobody runs
    log_event("meet_respawn_scheduled", audience="user", level="warning", span="lifecycle.callback",
              meeting_id=str(row["id"]),
              fields={"pod": pod_next, "of": pol.pods, "signed_in": next_signed_in, "delay_s": delay,
                      "rule": rule, "after": "refusal" if refused else "dead_end",
                      "refused_on_node": attempt["node"]})
    return new_block


def is_meet_refusal(body: Mapping[str, Any]) -> bool:
    """A bot's terminal saying Meet refused the join (`GoogleJoinRefusedError` of the join module)."""
    if body.get("status") != "failed":
        return False
    texts = (_evidence(body).get("detail"), body.get("reason"), body.get("error_details"))
    return any(isinstance(t, str) and REFUSAL_MARKER in t for t in texts)


def is_pre_lobby_dead_end(body: Mapping[str, Any]) -> bool:
    """A bot's failed terminal that is not a refusal: a page with no name field, a crash, a navigation error,
    a timeout. Whether it happened before the waiting room is read off the row, never off the bot's words."""
    if body.get("status") != "failed" or is_meet_refusal(body):
        return False
    return body.get("completion_reason") not in NOT_RETRIED and not is_host_refusal(body)


def is_host_refusal(body: Mapping[str, Any]) -> bool:
    """A bot's terminal saying the host turned it away. No new pod follows a host's no, also when the report of
    the waiting room never arrived. The platform's own refusals end with the same completion reason and name
    another owner in `join_evidence`; a bot that names no owner is taken to mean the host."""
    return (body.get("completion_reason") == "awaiting_admission_rejected"
            and _evidence(body).get("attribution") in (None, "host_action"))


def as_final_refusal(body: Mapping[str, Any]) -> dict:
    """The terminal a Meet refusal lands as: `platform_join_refused`, graded `system_fault`, whether or not
    new pods were tried and whatever reason an older bot stamped on it."""
    out = {**body, "completion_reason": REFUSED_COMPLETION_REASON}
    ev = body.get("join_evidence")
    if isinstance(ev, Mapping):
        out["join_evidence"] = {**ev, "reason": REFUSED_COMPLETION_REASON, "attribution": "system_fault"}
    return out


async def write_block(repo: Any, meeting_id: Any, block: Mapping[str, Any],
                      *, instead_of: Optional[Mapping[str, Any]] = None) -> bool:
    """Store the block on the row. False, and logged, when it could not be stored. With ``instead_of`` it is stored
    only while the row still holds that block; False when it does not."""
    try:
        if instead_of is not None:
            return bool(await repo.merge_meeting_data(
                meeting_id, {KEY: dict(block)}, only_if={KEY: dict(instead_of)}))
        await repo.merge_meeting_data(meeting_id, {KEY: dict(block)})
        return True
    except Exception as e:  # noqa: BLE001
        log_event("meet_respawn_write_failed", audience="system", level="warning",
                  span="meetings.meet_respawn", meeting_id=str(meeting_id),
                  fields={"error": type(e).__name__})
        return False


async def _meeting_of_session(repo: Any, session_uid: Any) -> Optional[Mapping[str, Any]]:
    """The meeting row of a bot session; None when unknown or the store cannot answer."""
    getter = getattr(repo, "get_meeting_by_session", None)
    if getter is None or not session_uid:
        return None
    try:
        return await getter(session_uid=session_uid)
    except Exception as e:  # noqa: BLE001
        log_event("meet_respawn_lookup_failed", audience="system", level="warning",
                  span="lifecycle.callback", fields={"error": type(e).__name__})
        return None


def _already_scheduled_for(block: Any, session_uid: Any) -> bool:
    """The same bot's terminal again while its next pod is due: already counted, and that pod still comes."""
    if not isinstance(block, Mapping) or block.get("state") not in WAITING_STATES:
        return False
    return (list(block.get("attempts") or []) or [{}])[-1].get("session_uid") == session_uid


def _eligible(row: Mapping[str, Any], block: Any, session_uid: Any) -> bool:
    """A Google Meet row before the waiting room, not stopped, whose latest bot is the one that reports.

    `spawning` counts too: the new bot may report before the sweep marks its spawn `running`.
    """
    return (row.get("platform") == PLATFORM
            and isinstance(block, Mapping)
            and block.get("state") in (RUNNING, SPAWNING)
            and row.get("status") in PRE_LOBBY_STATUSES
            and not (row.get("data") or {}).get("stop_requested")
            and row.get("latest_session_uid") == session_uid)


def _attempt(row: Mapping[str, Any], block: Mapping[str, Any], body: Mapping[str, Any], *,
             refused: bool, at: datetime) -> dict:
    """What the block keeps of this pod."""
    ev = _evidence(body)
    return {
        "session_uid": body.get("connection_id"),
        "signed_in": bool(block.get("signed_in_pod")),
        "refused": refused,
        "workload_id": row.get("bot_container_id"),
        "node": ev.get("node") if isinstance(ev.get("node"), str) else None,
        "screenshot_key": ev.get("screenshot_key") if isinstance(ev.get("screenshot_key"), str) else None,
        "detail": str(ev.get("detail") or body.get("reason") or "")[:300],
        "at": iso(at),
    }


def _last_pod(block: Mapping[str, Any], rule: str, pol: Policy, pod_next: int, *,
              now: datetime, delay: float) -> bool:
    """No pod follows: this one was signed-in, the rule is `fail`, the pods are used up, or a guest retry
    would start past the window counted from the first spawn."""
    if block.get("signed_in_pod") or rule == FAIL or not pol.enabled or pod_next > pol.pods:
        return True
    first_at = parse_time(block.get("first_at")) or now
    return rule == GUEST_RETRY and (now + timedelta(seconds=delay) - first_at).total_seconds() > pol.window_s


def _name_the_missing_account(block: Mapping[str, Any], body: Any) -> None:
    """When this guest ran only because no bot account was free, the reason the caller applies says why."""
    why = POOL_BUSY_REASON if block.get("pool_busy") else NO_ACCOUNT_REASON if block.get("no_account") else None
    if why and isinstance(body, dict):
        body["reason"] = f"{why}; retried as a guest: {str(body.get('reason') or '')[:300]}"


async def _close(repo: Any, row: Mapping[str, Any], block: Any, session_uid: Any,
                 body: Mapping[str, Any]) -> None:
    """The meeting's last bot ended and no pod follows: close an open block, so it never reads `running` on
    an ended meeting. An older bot's late report changes nothing."""
    if (not isinstance(block, Mapping) or block.get("state") not in OPEN_STATES
            or row.get("latest_session_uid") != session_uid):
        return
    closed = {k: v for k, v in block.items() if k != "next_at"}
    closed["state"] = EXHAUSTED if body.get("status") == "failed" else ENDED
    await write_block(repo, row["id"], closed)


def _evidence(body: Mapping[str, Any]) -> Mapping[str, Any]:
    ev = body.get("join_evidence")
    return ev if isinstance(ev, Mapping) else {}
