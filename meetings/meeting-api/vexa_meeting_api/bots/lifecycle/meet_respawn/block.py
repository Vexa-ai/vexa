"""The `meet_respawn` block on a meeting's data: its attempts, its state, and what others read off it.

    data.meet_respawn = {
        "spawn": the first request's SPAWN_FIELDS,
        "rule": what follows a guest's failure,
        "first_at": ISO, "next_at": ISO | absent,
        "state": running | pending | spawning | exhausted | cancelled | ended,
        "signed_in_pod": bool | absent, "pool_busy": true | absent, "no_account": true | absent,
        "attempts": [{session_uid, signed_in, refused, workload_id, node, screenshot_key, detail, at}],
    }

`next_at` is the schedule: it is on the row, so a restart of the service loses nothing. A `refused` attempt is
also the room's memory: the room's next bot starts signed-in.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping, Optional

from vexa_meeting_api.bots.lifecycle.meet_respawn.policy import GUEST_RETRY, policy, rule_of

KEY = "meet_respawn"
PLATFORM = "google_meet"

#: Row statuses a respawn may run from: the bot never reached the waiting room. `awaiting_admission` means
#: a host could see a request, and a new bot over it would be an illegal `joining` edge.
PRE_LOBBY_STATUSES = frozenset({"requested", "joining"})

RUNNING, PENDING, SPAWNING, EXHAUSTED, CANCELLED = "running", "pending", "spawning", "exhausted", "cancelled"
#: The bot got in and the meeting ended (a terminal that is no join failure).
ENDED = "ended"
#: A bot is on its way in, or the next one is due.
OPEN_STATES = frozenset({RUNNING, PENDING, SPAWNING})
#: The row's current workload is a retired attempt: its death is not the meeting's end.
WAITING_STATES = frozenset({PENDING, SPAWNING})

#: The request fields a respawn repeats. Everything else a spawn needs is on the row already or is
#: resolved again per spawn. No secret is stored here.
SPAWN_FIELDS = ("bot_name", "language", "allowed_languages", "task", "transcription_tier", "automatic_leave",
                "chat_notice", "chat_notice_first", "chat_stop_words", "chat_leave_out_words", "participant_audio")


def initial_block(spawn: Mapping[str, Any], *, now: Optional[datetime] = None,
                  rule: Any = None, account_choice: Optional[str] = None) -> dict:
    """The block a qualifying first spawn writes on its row, with the meeting's ``guest_prelobby_failure``
    rule as resolved for its owner at that spawn. A request that named ``bot_account: "none"`` asked for a
    guest bot: its retries stay guests (``guest_retry``), whatever the policy says."""
    return {
        "spawn": {k: spawn.get(k) for k in SPAWN_FIELDS if spawn.get(k) is not None},
        "first_at": iso(now or now_utc()),
        "state": RUNNING,
        "rule": GUEST_RETRY if account_choice == "none" else rule_of(rule),
        "attempts": [],
    }


def qualifies(platform: str, authenticated: bool, hot: Optional[Mapping[str, Any]] = None) -> bool:
    """May this spawn be respawned: a Google Meet guest whose policy allows more than one pod. A signed-in
    first bot would rejoin as the same account."""
    return platform == PLATFORM and not authenticated and policy(hot).enabled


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


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).isoformat()


def parse_time(v: Any) -> Optional[datetime]:
    if not isinstance(v, str):
        return None
    try:
        t = datetime.fromisoformat(v)
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
