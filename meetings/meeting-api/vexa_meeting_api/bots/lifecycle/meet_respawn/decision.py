"""Google Meet refusal: join again from a NEW bot pod, on the same meeting.

Meet refuses some anonymous knocks outright: ``CreateMeetingDevice`` answers 403, the page shows "You
can't join this video call", and no request ever reaches the host. The bot knocks again on the same
page (``@vexa/join`` refusal.ts) and gives up after its knocks with ``google_meet_join_refused``. On
prod a refusal held for all 10 knocks of one bot while the same person's next bot, a
new pod, got in on its second knock 35 s later: the refusal sticks to a bot, not to a knock.

So a refused bot is not the end of the meeting. When its terminal callback says
``google_meet_join_refused`` and the meeting is still on its way in:

  * the terminal is NOT applied — the meeting stays ``joining``, nobody is told it failed;
  * the attempt is recorded on ``data.meet_respawn`` and a new pod is due after a short wait
    (join_policy ``google_meet.respawnDelaysMs``, default 30 s then 60 s);
  * the sweep (``respawn_due``, every ``MEET_RESPAWN_INTERVAL_S``) starts the next bot on the same row
    through ``request_bot(respawn_of=…)`` — a new session, a new workload, preferring a node no
    earlier attempt ran on (``avoidNodes``, never required);
  * after ``google_meet.respawnPods`` pods (default 3), or when the next one would start later than
    ``google_meet.respawnWindowMs`` (default 900 s) after the first, the last refusal is applied as the
    meeting's terminal, as before.

A Google refusal is per room and deterministic, so the pod after an anonymous
refusal joins SIGNED-IN with a company bot account, and that is the last pod: there are no anonymous
retries. A signed-in pod refused, or no free account, applies the refusal as the terminal. The refused
attempt on the row is also the room's memory (bot_spawn/room_memory.py): the room's next bot starts
signed-in.

ANY guest pod that fails before
the lobby — refused, a page with no name field, an empty page, a timeout, a crash reported by
the runtime — is followed by what the meeting's policy ``guest_prelobby_failure`` says (resolved
per meeting at its first spawn from the owner's bot-context — the person's setting, else the
organisation's, else the default): ``retry_signed_in`` (default) — at once, a free company bot account;
``guest_retry`` — a guest again, within the pod budget and window; ``fail`` — the meeting fails. A
signed-in pod that fails ends the meeting; no free account (pool busy) is a guest retry instead; while
pods remain, the pod after it tries signed-in again, and a meeting whose last pod was such a guest
carries ``POOL_BUSY_REASON`` in its reason (a pod that got an account clears ``pool_busy``). A request
that named ``bot_account: "none"`` keeps guest pods (``guest_retry``). Only a refusal is the room's memory (``refused`` on the attempt).
Whatever ends the meeting closes the block: never ``running`` on a terminal meeting (``exhausted`` on a
failure, ``ended`` once the bot was in and the meeting ended).

The three numbers are part of the launch's join_policy (the same object that holds the bot's knock
policy; bounds in modules/join/src/join-policy.bounds.json): the one recorded on the meeting
(``data.bot_hot.join_policy``) wins, then the deployment's ``VEXA_MEET_RESPAWN_PODS`` /
``VEXA_MEET_RESPAWN_DELAYS_S`` / ``VEXA_MEET_RESPAWN_WINDOW_S``, then the table's defaults.

Only an anonymous FIRST bot starts the block: a signed-in one would rejoin as the same account. The state is
one block on the meeting row, written only here and by the stop route (``cancelled``):

    data.meet_respawn = {
        "spawn": {bot_name, language, allowed_languages, task, transcription_tier, automatic_leave,
                  chat_notice, chat_stop_words},
        "first_at": ISO, "state": running | pending | spawning | exhausted | cancelled | ended,
        "next_at": ISO | absent,
        "attempts": [{session_uid, signed_in, refused, workload_id, node, screenshot_key, detail, at}],
    }

There is no durable scheduler in prod (``scheduling/`` is eval-only), so ``next_at`` on the row plus
the single-flight sweep IS the scheduler: a meeting-api restart loses nothing.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping, Optional

from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.doors.outbound.runtime_fault import RESPAWN_HEADS

KEY = "meet_respawn"
REFUSAL_MARKER = "google_meet_join_refused"
PLATFORM = "google_meet"

#: Row statuses a respawn may run from: the bot never reached the waiting room. A refused bot's row is
#: `joining`; `awaiting_admission` means a host could see a request, and a new bot over it would be an
#: illegal `joining` edge.
PRE_LOBBY_STATUSES = frozenset({"requested", "joining"})

RUNNING, PENDING, SPAWNING, EXHAUSTED, CANCELLED = "running", "pending", "spawning", "exhausted", "cancelled"
#: The bot got in and the meeting ended (a terminal that is no join failure).
ENDED = "ended"
#: States in which the block is still open (a bot is on its way in, or the next one is due).
OPEN_STATES = frozenset({RUNNING, PENDING, SPAWNING})
#: Completion reasons a pre-lobby failure carries that no new pod can change: the user stopped it, or the
#: request itself is invalid. Every other pre-lobby failure is a dead end the next pod may get past.
NOT_RETRIED = frozenset({"stopped", "validation_error"})
#: States in which the row's current workload is a retired attempt (its death is not the meeting's end).
WAITING_STATES = frozenset({PENDING, SPAWNING})

#: The request fields a respawn repeats. Everything else a spawn needs is on the row already
#: (constructed_meeting_url, transcribe/recording flags, webhook, workspace) or re-resolved per spawn
#: (transcription backend, credentials) — no secret is stored here.
SPAWN_FIELDS = ("bot_name", "language", "allowed_languages", "task", "transcription_tier", "automatic_leave",
                "chat_notice", "chat_stop_words")


@dataclass(frozen=True)
class Policy:
    pods: int                   # bot pods per meeting, the first included; 1 turns the respawn off
    delays_s: tuple[float, ...]  # wait before pod 2, pod 3, …; the last value repeats
    window_s: float             # no pod starts later than this after the first spawn

    @property
    def enabled(self) -> bool:
        return self.pods > 1

    def delay_before(self, pod: int) -> float:
        """Wait before pod number ``pod`` (2 = the first respawn)."""
        i = max(0, min(pod - 2, len(self.delays_s) - 1))
        return self.delays_s[i]


def env_policy(env: Optional[Mapping[str, str]] = None) -> dict:
    """The deployment's respawn env (VEXA_MEET_RESPAWN_*), as join_policy ``google_meet`` fields.
    A value that is not a number inside the bounds is left out."""
    env = os.environ if env is None else env

    def num(name: str, lo: int, hi: int) -> Optional[int]:
        raw = (env.get(name) or "").strip()
        try:
            v = int(raw)
        except ValueError:
            return None
        return v if lo <= v <= hi else None

    out: dict = {}
    pods = num("VEXA_MEET_RESPAWN_PODS", 1, 5)
    if pods is not None:
        out["respawnPods"] = pods
    window = num("VEXA_MEET_RESPAWN_WINDOW_S", 60, 1800)
    if window is not None:
        out["respawnWindowMs"] = window * 1000
    raw = (env.get("VEXA_MEET_RESPAWN_DELAYS_S") or "").strip()
    if raw:
        try:
            parsed = [int(round(float(x) * 1000)) for x in raw.split(",")]
            if parsed and all(0 <= d <= 300_000 for d in parsed):
                out["respawnDelaysMs"] = parsed
        except (ValueError, OverflowError):      # «inf» is a float
            pass
    return out


def policy(hot: Optional[Mapping[str, Any]] = None) -> Policy:
    """The respawn policy of a launch: the ``google_meet`` respawn fields of its hot join_policy
    (``data.bot_hot``, already held to the bounds), else the deployment's env, else the defaults."""
    from vexa_meeting_api.bots.hot import BOUNDS

    given = ((hot or {}).get("join_policy") or {}).get("google_meet") or {}
    env = env_policy()

    def pick(k: str):
        return given[k] if k in given else env[k] if k in env else BOUNDS["google_meet"][k]["default"]

    return Policy(pods=int(pick("respawnPods")),
                  delays_s=tuple(d / 1000 for d in pick("respawnDelaysMs")) or (0.0,),
                  window_s=pick("respawnWindowMs") / 1000)


def launch_policy(data: Optional[Mapping[str, Any]]) -> Policy:
    """The respawn policy recorded for the meeting's launch."""
    return policy((data or {}).get("bot_hot"))


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).isoformat()


def _parse(v: Any) -> Optional[datetime]:
    if not isinstance(v, str):
        return None
    try:
        t = datetime.fromisoformat(v)
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def initial_block(spawn: Mapping[str, Any], *, now: Optional[datetime] = None,
                  rule: Any = None, account_choice: Optional[str] = None) -> dict:
    """The block a qualifying first spawn writes on its row, with the meeting's ``guest_prelobby_failure``
    rule as resolved for its owner at that spawn. A request that named ``bot_account: "none"`` asked for a
    guest bot: its retries stay guests (``guest_retry``), whatever the policy says."""
    return {
        "spawn": {k: spawn.get(k) for k in SPAWN_FIELDS if spawn.get(k) is not None},
        "first_at": _iso(now or _now()),
        "state": RUNNING,
        "rule": GUEST_RETRY if account_choice == "none" else rule_of(rule),
        "attempts": [],
    }


def qualifies(platform: str, authenticated: bool, hot: Optional[Mapping[str, Any]] = None) -> bool:
    return platform == PLATFORM and not authenticated and policy(hot).enabled


def _raw_evidence(body: Mapping[str, Any]) -> Mapping[str, Any]:
    ev = body.get("join_evidence")
    return ev if isinstance(ev, Mapping) else {}


def is_meet_refusal(body: Mapping[str, Any]) -> bool:
    """A bot's terminal saying Meet refused the join (``@vexa/join`` GoogleJoinRefusedError)."""
    if body.get("status") != "failed":
        return False
    texts = (_raw_evidence(body).get("detail"), body.get("reason"), body.get("error_details"))
    return any(isinstance(t, str) and REFUSAL_MARKER in t for t in texts)


def is_pre_lobby_dead_end(body: Mapping[str, Any]) -> bool:
    """A bot's failed terminal that is NOT a refusal («Could not locate name input … visible text
    buttons: (none)», a crash, a navigation error, a timeout). Whether it happened before the lobby is
    read off the row (``PRE_LOBBY_STATUSES``) in ``on_bot_terminal``, never off the bot's own words."""
    if body.get("status") != "failed" or is_meet_refusal(body):
        return False
    return body.get("completion_reason") not in NOT_RETRIED


#: The policy ``guest_prelobby_failure``: what
#: follows a GUEST pod that fails before the lobby — refused, a page with no name field, an empty page,
#: a timeout. ``retry_signed_in`` (the default): at once, a free company bot account; ``guest_retry``:
#: a guest again, within the pod budget (the earlier rule); ``fail``: the meeting fails.
POLICY_KEY = "guest_prelobby_failure"
RETRY_SIGNED_IN, GUEST_RETRY, FAIL = "retry_signed_in", "guest_retry", "fail"
GUEST_FAILURE_RULES = (RETRY_SIGNED_IN, GUEST_RETRY, FAIL)
DEFAULT_RULE = RETRY_SIGNED_IN


def rule_of(value: Any) -> str:
    """A stored policy value, or the default for anything else (unset, unknown, a typo)."""
    v = str(value or "").strip().lower()
    return v if v in GUEST_FAILURE_RULES else DEFAULT_RULE


def guest_failure_rule(block: Mapping[str, Any]) -> str:
    """The rule this meeting resolved at its first spawn (``block["rule"]``); a block written before the
    policy existed reads the default."""
    return rule_of(block.get("rule"))


def tried_nodes(block: Mapping[str, Any]) -> list[str]:
    """Nodes earlier attempts ran on, oldest first, deduplicated (the runtime takes at most 10)."""
    out: list[str] = []
    for a in block.get("attempts") or []:
        node = a.get("node") if isinstance(a, Mapping) else None
        if isinstance(node, str) and node and node not in out:
            out.append(node)
    return out[-10:]


def waiting_on_respawn(data: Optional[Mapping[str, Any]]) -> bool:
    """True while the next pod is due or starting (no live bot of this meeting is on its way in)."""
    block = (data or {}).get(KEY)
    return isinstance(block, Mapping) and block.get("state") in WAITING_STATES


def next_is_due(data: Optional[Mapping[str, Any]]) -> bool:
    """True while the next pod is due and nothing has begun to start it."""
    block = (data or {}).get(KEY)
    return isinstance(block, Mapping) and block.get("state") == PENDING


def retired_workload(data: Optional[Mapping[str, Any]], workload_id: Optional[str]) -> bool:
    """True when ``workload_id`` is a refused attempt's pod and the next pod is due or starting: its
    end is that attempt's end, not the meeting's."""
    if not workload_id or not waiting_on_respawn(data):
        return False
    attempts = ((data or {}).get(KEY) or {}).get("attempts") or []
    return any(isinstance(a, Mapping) and a.get("workload_id") == workload_id for a in attempts)


def bot_not_heard(status: Optional[str], data: Optional[Mapping[str, Any]]) -> bool:
    """True while the bot on its way may not have reported yet: the row is ``requested``, or ``joining`` from
    an earlier pod of the same meeting."""
    block = (data or {}).get(KEY)
    return status == "requested" or (
        status == "joining" and isinstance(block, Mapping) and bool(block.get("attempts")))


async def on_bot_terminal(repo: Any, body: Mapping[str, Any], *, now: Optional[datetime] = None) -> Optional[dict]:
    """Decide what a bot's terminal callback means for its meeting.

    Returns the updated block when a new pod is scheduled — the caller then acknowledges the callback
    WITHOUT applying the terminal. Returns None when the terminal applies as usual (not a Meet refusal,
    not eligible, or the last pod), after recording a final attempt on the block where there is one.
    Best-effort: any failure here returns None, so the terminal applies exactly as before."""
    refused = is_meet_refusal(body)
    dead_end = is_pre_lobby_dead_end(body)
    if body.get("status") not in ("failed", "completed"):
        return None
    getter = getattr(repo, "get_meeting_by_session", None)
    session_uid = body.get("connection_id")
    if getter is None or not session_uid:
        return None
    try:
        row = await getter(session_uid=session_uid)
    except Exception as e:  # noqa: BLE001
        log_event("meet_respawn_lookup_failed", audience="system", level="warning",
                  span="lifecycle.callback", fields={"error": type(e).__name__})
        return None
    if not row:
        return None
    data = row.get("data") or {}
    block = data.get(KEY)
    if (isinstance(block, Mapping) and block.get("state") in WAITING_STATES
            and (list(block.get("attempts") or []) or [{}])[-1].get("session_uid") == session_uid):
        # The same bot's terminal again (a redelivered callback) while its next pod is due: already
        # counted, and the next pod still comes. Acknowledged without applying it.
        return dict(block)
    if not (refused or dead_end):
        # Not a join failure this module retries: the meeting ends here, and so does its block.
        await _close(repo, row, block, session_uid, body)
        return None
    if (
        row.get("platform") != PLATFORM
        or not isinstance(block, Mapping)
        # SPAWNING too: the new bot may report before the sweep marks its spawn RUNNING.
        or block.get("state") not in (RUNNING, SPAWNING)
        or row.get("status") not in PRE_LOBBY_STATUSES
        or data.get("stop_requested")
        or row.get("latest_session_uid") != session_uid   # an older bot's late report changes nothing
    ):
        await _close(repo, row, block, session_uid, body)
        return None
    pol = launch_policy(data)
    now = now or _now()
    ev = _raw_evidence(body)
    signed_in = bool(block.get("signed_in_pod"))
    attempt = {
        "session_uid": session_uid,
        "signed_in": signed_in,
        "refused": refused,
        "workload_id": row.get("bot_container_id"),
        "node": ev.get("node") if isinstance(ev.get("node"), str) else None,
        "screenshot_key": ev.get("screenshot_key") if isinstance(ev.get("screenshot_key"), str) else None,
        "detail": str(ev.get("detail") or body.get("reason") or "")[:300],
        "at": _iso(now),
    }
    attempts = [*list(block.get("attempts") or []), attempt]
    pod_next = len(attempts) + 1
    first_at = _parse(block.get("first_at")) or now
    delay = pol.delay_before(pod_next)
    next_at = now + timedelta(seconds=delay)
    new_block = {**block, "attempts": attempts}
    # What follows a guest pod's pre-lobby failure is the meeting's policy (a policy entry with a
    # default, ``guest_prelobby_failure``, resolved per meeting at its first spawn — the person's
    # setting, else the organisation's, else RETRY_SIGNED_IN). A signed-in pod that fails ends the meeting.
    rule = guest_failure_rule(block)
    if signed_in or rule == FAIL:
        exhaust = True
    else:
        exhaust = (not pol.enabled or pod_next > pol.pods
                   or (rule == GUEST_RETRY and (next_at - first_at).total_seconds() > pol.window_s))
    next_signed_in = rule == RETRY_SIGNED_IN
    if next_signed_in:
        next_at = now            # at once (the sweep's next tick): no wait buys a signed-in bot anything
        delay = 0.0
    if exhaust:
        if block.get("pool_busy") and isinstance(body, dict):
            # The guest fallback after a busy pool failed too: the meeting's reason says why no
            # signed-in bot was tried (the caller applies this body as the terminal).
            body["reason"] = f"{POOL_BUSY_REASON}; retried as a guest: {str(body.get('reason') or '')[:300]}"
        new_block.update(state=EXHAUSTED)
        new_block.pop("next_at", None)
        await _write(repo, row["id"], new_block)
        log_event("meet_respawn_exhausted", audience="user", level="warning", span="lifecycle.callback",
                  meeting_id=str(row["id"]), fields={"pods": len(attempts), "node": attempt["node"],
                                                      "rule": rule, "signed_in": signed_in})
        return None
    new_block.update(state=PENDING, next_at=_iso(next_at), signed_in_pod=next_signed_in)
    if not await _write(repo, row["id"], new_block):
        return None   # unrecorded → apply the terminal, never strand the meeting on a retry nobody runs
    log_event("meet_respawn_scheduled", audience="user", level="warning", span="lifecycle.callback",
              meeting_id=str(row["id"]),
              fields={"pod": pod_next, "of": pol.pods, "signed_in": next_signed_in, "delay_s": delay,
                      "rule": rule, "after": "refusal" if refused else "dead_end",
                      "refused_on_node": attempt["node"]})
    return new_block


async def _close(repo: Any, row: Mapping[str, Any], block: Any, session_uid: Any,
                 body: Mapping[str, Any]) -> None:
    """The meeting's last bot ended and no pod follows: an open block is closed, so it never reads
    ``running`` on a terminal meeting. An older bot's late report, or a block already closed,
    changes nothing."""
    if (not isinstance(block, Mapping) or block.get("state") not in OPEN_STATES
            or row.get("latest_session_uid") != session_uid):
        return
    closed = {k: v for k, v in block.items() if k != "next_at"}
    closed["state"] = EXHAUSTED if body.get("status") == "failed" else ENDED
    await _write(repo, row["id"], closed)


async def _write(repo: Any, meeting_id: Any, block: Mapping[str, Any]) -> bool:
    try:
        await repo.merge_meeting_data(meeting_id, {KEY: dict(block)})
        return True
    except Exception as e:  # noqa: BLE001
        log_event("meet_respawn_write_failed", audience="system", level="warning",
                  span="meetings.meet_respawn", meeting_id=str(meeting_id),
                  fields={"error": type(e).__name__})
        return False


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
    """Start the next pod for every meeting whose respawn is due. Returns how many were started.

    Run single-flight across replicas (``__main__``'s ``_guarded``). A row is marked ``spawning``
    before its spawn, so a slow spawn is never doubled by the next tick; a spawn that cannot start
    lands the row on its terminal through ``request_bot``'s own failure path.

    ``resolve_account(row)`` answers the company bot account the signed-in pod joins as, or None. On None,
    or a raise (every account busy, the store cannot answer), the pod joins as a guest instead, and the
    block records ``pool_busy``: if that guest fails too, the meeting's reason starts with
    ``POOL_BUSY_REASON``."""
    from vexa_meeting_api.bots.spawn.ports import MaxBotsExceeded, QuotaExceeded, SpawnFailed
    from vexa_meeting_api.bots.spawn.service import MeetingStopped, request_bot

    lister = getattr(repo, "list_meet_respawns", None)
    if lister is None:
        return 0
    now = now or _now()
    started = 0
    for item in await lister():
        block = item.get("block") or {}
        due = _parse(block.get("next_at"))
        if block.get("state") != PENDING or due is None or due > now:
            continue
        row = await repo.get_meeting(item["id"])
        if not row or row.get("status") not in PRE_LOBBY_STATUSES:
            continue
        data = row.get("data") or {}
        block = data.get(KEY) or {}
        if block.get("state") != PENDING:
            continue
        pod = len(block.get("attempts") or []) + 1
        if not await _write(repo, row["id"], {**block, "state": SPAWNING}):
            continue
        spawn = dict(block.get("spawn") or {})
        account = None
        if block.get("signed_in_pod"):
            try:
                account = await resolve_account(row) if resolve_account is not None else None
            except Exception as e:  # noqa: BLE001 — the account store or the busy check failed
                account = None
                log_event("meet_respawn_account_error", audience="system", level="error",
                          span="meetings.meet_respawn", meeting_id=str(row["id"]),
                          fields={"pod": pod, "error": type(e).__name__})
            if account is not None and block.get("pool_busy"):
                block = {k: v for k, v in block.items() if k != "pool_busy"}
                if not await _write(repo, row["id"], {**block, "state": SPAWNING}):
                    continue
            if account is None:
                # No free company bot account this person may use (every one in other meetings, none
                # usable, or the store failed): a guest retry instead of a failed meeting
                # (failing a meeting we could still try as a guest is worse for the person).
                # The block records it; if that guest fails too, the meeting's reason names the busy pool.
                block = {**block, "signed_in_pod": False, "pool_busy": True}
                if not await _write(repo, row["id"], {**block, "state": SPAWNING}):
                    continue   # unrecorded guest pod would be counted as signed-in; the next tick retries
                log_event("meet_respawn_pool_busy_as_guest", audience="user", level="warning",
                          span="meetings.meet_respawn", meeting_id=str(row["id"]), fields={"pod": pod})
        try:
            await request_bot(
                repo, runtime,
                authority=authority,
                user_id=row["user_id"],
                platform=row["platform"],
                native_meeting_id=row["native_meeting_id"],
                meeting_url=data.get("constructed_meeting_url"),
                recording_enabled=bool(data.get("recording_enabled", False)),
                transcribe_enabled=bool(data.get("transcribe_enabled", True)),
                voice_agent_enabled=data.get("voice_agent_enabled") is True,
                token_secret=token_secret,
                redis_url=redis_url,
                redis_grant=redis_grant,
                respawn_of=row,
                bot_account=account,
                avoid_nodes=tried_nodes(block) or None,
                **{k: spawn[k] for k in SPAWN_FIELDS if k in spawn},
            )
        except MeetingStopped:
            continue   # the spawn fence terminalized it as stopped
        except Exception as e:  # noqa: BLE001 — request_bot already failed the row where it could
            # A refusal with a sentence of its own is told; anything else is an internal error.
            told = (str(e)[:200] if isinstance(e, (SpawnFailed, QuotaExceeded, MaxBotsExceeded))
                    else "an internal error")
            log_event("meet_respawn_spawn_failed", audience="user", level="error",
                      span="meetings.meet_respawn", meeting_id=str(row["id"]),
                      fields={"pod": pod, "error": type(e).__name__, "detail": told})
            fresh = await repo.get_meeting(row["id"])
            if fresh and fresh.get("status") in PRE_LOBBY_STATUSES:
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
            continue
        fresh = await repo.get_meeting(row["id"])
        fresh_block = ((fresh or {}).get("data") or {}).get(KEY) or block
        if fresh_block.get("state") == SPAWNING:
            nb = {**fresh_block, "state": RUNNING}
            nb.pop("next_at", None)
            await _write(repo, row["id"], nb)
        started += 1
        log_event("meet_respawn_started", audience="user", span="meetings.meet_respawn",
                  meeting_id=str(row["id"]), fields={"pod": pod, "avoid_nodes": tried_nodes(block)})
    return started


#: The head of a meeting's failure reason when its signed-in retry found no free company bot account.
POOL_BUSY_REASON = "no free signed-in bot account (every company bot account is in another meeting)"

#: The completion reason a meeting lands on when Meet refused every pod.
REFUSED_COMPLETION_REASON = "platform_join_refused"


def as_final_refusal(body: Mapping[str, Any]) -> dict:
    """The terminal a Meet refusal lands as: ``platform_join_refused``, graded ``system_fault`` —
    whether or not new pods were tried, and whatever reason an older bot stamped on it."""
    out = {**body, "completion_reason": REFUSED_COMPLETION_REASON}
    ev = body.get("join_evidence")
    if isinstance(ev, Mapping):
        out["join_evidence"] = {**ev, "reason": REFUSED_COMPLETION_REASON, "attribution": "system_fault"}
    return out
