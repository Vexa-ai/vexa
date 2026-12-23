"""The admission queue: a bot request over its account's ceiling waits instead of being refused.

Active only when identity's ``bot_limits.admission`` has ``mode`` ``on`` and ``queue`` ``on``. Anything
else (``queue`` unset or ``off``, ``mode`` ``off`` or ``shadow``, no ``bot_limits`` at all) refuses
the request over the ceiling with 429, exactly as before. Only ``POST /bots`` starting a new meeting
is queued; a continued meeting, a Meet respawn, a calendar auto-join, a voice note and a call keep
their own handling.

ENQUEUE. ``request_bot`` hits ``MaxBotsExceeded`` on the insert, or the deciding service refuses the
start with ``concurrency_limit_reached`` (``AUTHORITY_FULL_REASON``), with the queue on: the meeting row is
written with status ``queued`` instead (or a planned row for the same room is moved to ``queued``),
under the same per-account lock and dedup as a start. The row holds:

* ``data.admission_queue``: ``queued_at``, ``deadline`` and, once it leaves, ``admitted_at`` or
  ``expired_at``. Served with the meeting.
* ``data.queued_request``: what the start needs to run again (the meeting URL, passcode, language,
  bot name and so on). Never served and never sent in a webhook; removed when the row leaves the
  queue.

The answer is 202 with the meeting, status ``queued``, and ``data.admission_queue`` adding
``position`` (1 = next for this account) and ``expected_admit_at``: now + position / the account's
observed admit rate over the last ``RATE_WINDOW_S``, or null when nothing was admitted in that window.

ADMIT. A sweep (single-flighted across replicas) reads the queued rows oldest first and takes the
accounts in turn, oldest waiting account first: each turn tries that account's oldest request only,
so an account's requests are admitted in order and one busy account cannot hold up the others. A try
runs the whole start again on the queued row (``request_bot(admit_queued=row)``): the account's cap and
ceiling are read again from identity (an unreadable cap keeps the request queued), the seat is counted
under the account lock, and the row moves to ``requested`` only if a seat
is free. Over the ceiling, refused again by the deciding service with ``concurrency_limit_reached``, or
the runtime has no room for the pod yet, the row stays queued for the next sweep (until its deadline).
Any other refusal by the deciding service fails the request. Rounds repeat while one admits something, up to ``MAX_ADMITS_PER_TICK``.

EXPIRE. A request still queued at its ``deadline`` (``VEXA_BOT_ADMISSION_QUEUE_MAX_WAIT_S`` after it
was queued, default 900 s) fails with ``failure_reason`` naming the wait and ``completion_reason``
``start_failed``. A request whose start is refused for good (the meeting URL, the language or the
transcription backend no longer passes) fails the same way with that reason. A stop on a queued row
cancels it like a planned one.

Switching the queue off stops new requests from queueing; the sweep keeps admitting or expiring the
ones already queued, so nothing is left behind.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Iterable, Optional

from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.bots.spawn import admission

STATUS = "queued"
INFO_KEY = "admission_queue"
REQUEST_KEY = "queued_request"
DEFAULT_MAX_WAIT_S = 900
#: How far back the admit rate behind ``expected_admit_at`` is read.
RATE_WINDOW_S = 900
#: The most queued rows one sweep reads.
SWEEP_ROW_LIMIT = 2000
#: The most requests one sweep admits.
MAX_ADMITS_PER_TICK = 100

#: The fields of a start that ``request_bot`` needs to run it again from the queue.
REPLAY_FIELDS = (
    "bot_name", "passcode", "meeting_url", "teams_base_host", "language", "allowed_languages", "task",
    "transcription_tier", "recording_enabled", "transcribe_enabled", "automatic_leave",
    "bot_account_choice", "key_id", "voice_agent_enabled", "chat_notice", "chat_stop_words",
)


#: The one reason value service-authority.v1 declares (its schema and golden Decision.full.json): a
#: start refused only because the account is at its concurrent bot cap, which the caller may queue and
#: ask again. Such a refusal queues a new meeting and keeps a queued one waiting, like a start over this
#: service's own ceiling. Every other reason stays opaque.
AUTHORITY_FULL_REASON = "concurrency_limit_reached"


def account_cap(bot_context: Any) -> Optional[int]:
    """The account's bot cap as identity states it now: the bot-context's ``max_concurrent``, else
    ``bot_limits.max_concurrent_bots``; None when neither is readable."""
    if isinstance(bot_context, dict):
        cap = admission._int(bot_context.get("max_concurrent"))
        if cap is not None:
            return cap
    limits = admission.read_limits(bot_context)
    return admission._int(limits.get("max_concurrent_bots")) if limits is not None else None


# ── settings ─────────────────────────────────────────────────────────────────────────────────────

def enabled(bot_context: Any) -> bool:
    """Whether identity's limits for this account turn the queue on (``mode`` and ``queue`` both on)."""
    limits = admission.read_limits(bot_context)
    if limits is None:
        return False
    adm = limits.get("admission") if isinstance(limits.get("admission"), dict) else {}
    return adm.get("mode") == "on" and adm.get("queue") == "on"


def max_queued_per_account() -> Optional[int]:
    """The most requests one account may have queued at once; past it a start is refused with 429 as
    before. ``VEXA_BOT_ADMISSION_QUEUE_MAX_PER_ACCOUNT``; unset or not a positive integer: no limit."""
    raw = (os.getenv("VEXA_BOT_ADMISSION_QUEUE_MAX_PER_ACCOUNT") or "").strip()
    try:
        value = int(raw)
    except ValueError:
        return None
    return value if value > 0 else None


def max_wait_s() -> int:
    raw = (os.getenv("VEXA_BOT_ADMISSION_QUEUE_MAX_WAIT_S") or "").strip()
    try:
        value = int(raw)
    except ValueError:
        return DEFAULT_MAX_WAIT_S
    return value if value > 0 else DEFAULT_MAX_WAIT_S


# ── pure helpers ─────────────────────────────────────────────────────────────────────────────────

def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    """Fixed width, so two of them order as text in the same order as in time (the expiry query)."""
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def parse_iso(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _data(row: dict) -> dict:
    data = row.get("data") if isinstance(row, dict) else None
    return data if isinstance(data, dict) else {}


def entry_info(now: datetime, wait_s: Optional[int] = None) -> dict:
    """``data.admission_queue`` for a request queued at ``now``."""
    return {"queued_at": _iso(now), "deadline": _iso(now + timedelta(seconds=wait_s or max_wait_s()))}


def replay_of(fields: dict) -> dict:
    """The ``data.queued_request`` a start is run again from: only ``REPLAY_FIELDS``. The bot account
    is kept as the caller's choice, never as the account it resolved to: admit resolves it again."""
    return {k: fields.get(k) for k in REPLAY_FIELDS if fields.get(k) is not None}


def expected_admit_at(position: int, admitted_at: Iterable[Any], now: datetime,
                      window_s: int = RATE_WINDOW_S) -> Optional[str]:
    """now + position / the observed admit rate (admits per second over the last ``window_s``);
    None when nothing was admitted in the window."""
    since = now - timedelta(seconds=window_s)
    seen = [t for t in (parse_iso(a) for a in admitted_at) if t is not None and since <= t <= now]
    if not seen or position <= 0:
        return None
    rate = len(seen) / float(window_s)
    return _iso(now + timedelta(seconds=position / rate))


def waited_s(row: dict, now: datetime) -> Optional[float]:
    at = parse_iso(_data(row).get(INFO_KEY, {}).get("queued_at")
                   if isinstance(_data(row).get(INFO_KEY), dict) else None)
    return None if at is None else max(0.0, (now - at).total_seconds())


def is_expired(row: dict, now: datetime) -> bool:
    info = _data(row).get(INFO_KEY)
    deadline = parse_iso(info.get("deadline")) if isinstance(info, dict) else None
    return deadline is not None and now >= deadline


# ── the answer ───────────────────────────────────────────────────────────────────────────────────

async def describe(repo: Any, row: dict, now: Optional[datetime] = None) -> dict:
    """``data.admission_queue`` for the answer: the row's own entry plus ``position`` and
    ``expected_admit_at``. A view that cannot be read leaves both null."""
    now = now or _now()
    info = dict(_data(row).get(INFO_KEY) or {})
    info.update({"position": None, "expected_admit_at": None})
    try:
        view = await repo.admission_queue_view(user_id=row["user_id"], since=now - timedelta(seconds=RATE_WINDOW_S))
        queued = list(view.get("queued") or [])
        if row["id"] in queued:
            info["position"] = queued.index(row["id"]) + 1
            info["expected_admit_at"] = expected_admit_at(info["position"], view.get("admitted_at") or [], now)
    except Exception as e:  # noqa: BLE001 — the position is a courtesy; the request is queued either way
        log_event("bot_admission_queue_view_unreadable", audience="system", level="warning",
                  span="bots.create", user_id=row.get("user_id"), fields={"reason": type(e).__name__})
    return info


# ── the sweep ────────────────────────────────────────────────────────────────────────────────────

async def _leave(repo: Any, row: dict, *, reason: str, outcome: str, now: datetime) -> None:
    """Fail a request that leaves the queue without a bot, and drop its replay."""
    info = {**(_data(row).get(INFO_KEY) or {}), f"{outcome}_at": _iso(now)}
    ended = await repo.fail_meeting(
        meeting_id=row["id"], reason=reason, failure_stage=None, completion_reason="start_failed",
        data={INFO_KEY: info, REQUEST_KEY: None}, only_if=lambda status, data: status == STATUS)
    if ended is None:
        return
    from vexa_meeting_api.machinery.infra import metrics
    metrics.queue_left(outcome, waited_s(row, now))
    log_event("bot_admission_queue_left", audience="user", level="warning", span="bots.admit",
              user_id=row.get("user_id"), meeting_id=str(row["id"]),
              fields={"outcome": outcome, "reason": reason, "waited_s": waited_s(row, now)})


async def admit_tick(repo: Any, admit: Callable[[dict], Awaitable[Any]], *,
                     now: Optional[datetime] = None) -> dict:
    """One sweep. ``admit(row)`` runs the start again on the queued row; it returns when the row was
    admitted, raises ``StillQueued`` when there is no room yet, and raises anything else when the
    start is refused for good. Returns counts by outcome.

    Expired requests are read by their deadline, wherever they are in their account's queue. Then each
    round reads every account's OLDEST queued request (one per account, oldest account first) and tries
    each once, so no account's queue, however long, hides another account's. Rounds repeat while one
    admits something, up to ``MAX_ADMITS_PER_TICK``."""
    from vexa_meeting_api.machinery.infra import metrics

    if not hasattr(repo, "list_queued_heads"):
        return {}
    now = now or _now()
    counts = {"admitted": 0, "expired": 0, "failed": 0, "waiting": 0}
    for row in await repo.list_expired_queued(before=_iso(now), limit=SWEEP_ROW_LIMIT):
        await _leave(repo, row, outcome="expired", now=now,
                     reason=f"waited {max_wait_s()} s in the admission queue without a free bot slot")
        counts["expired"] += 1
    blocked: set = set()
    progress = True
    while progress and counts["admitted"] < MAX_ADMITS_PER_TICK:
        progress = False
        for row in order_heads(await repo.list_queued_heads(limit=SWEEP_ROW_LIMIT)):
            if row.get("user_id") in blocked or counts["admitted"] >= MAX_ADMITS_PER_TICK:
                continue
            if is_expired(row, now):
                continue
            try:
                await admit(row)
            except StillQueued:
                blocked.add(row.get("user_id"))     # no room for this account this sweep
                continue
            except Exception as e:  # noqa: BLE001 — a start refused for good fails that request only
                code = e.code if isinstance(e, Refused) else "start_refused"
                if not isinstance(e, Refused):
                    log_event("bot_admission_queue_start_refused", audience="operator", level="warning",
                              span="bots.admit", user_id=row.get("user_id"), meeting_id=str(row["id"]),
                              fields={"error": type(e).__name__})
                await _leave(repo, row, outcome="failed", now=now, reason=FAILURE_REASONS[code])
                counts["failed"] += 1
                progress = True
                continue
            metrics.queue_left("admitted", waited_s(row, now))
            log_event("bot_admission_queue_admitted", audience="user", span="bots.admit",
                      user_id=row.get("user_id"), meeting_id=str(row["id"]),
                      fields={"waited_s": waited_s(row, now)})
            counts["admitted"] += 1
            progress = True
    depth = await repo.count_queued() if hasattr(repo, "count_queued") else None
    if depth is not None:
        counts["waiting"] = depth
        if depth or metrics.QUEUE_DEPTH.value() is not None:
            metrics.QUEUE_DEPTH.set(depth)
    return counts


def order_heads(rows: Iterable[dict]) -> list[dict]:
    """Each account's oldest queued request, the oldest account first."""
    return sorted(rows, key=lambda r: r["id"])


#: The fixed reason a queued request fails with, by code: the owner and the webhooks read it, so it
#: never carries an exception's text.
FAILURE_REASONS = {
    "api_key_revoked": "the API key that queued this request was revoked or has expired",
    "workspace_access_lost": "the requester can no longer add meetings to this workspace",
    "bot_account_unavailable": "the bot account chosen for this request is no longer available",
    "start_refused": "the queued start was refused",
}

#: Workspace roles that may put a meeting into the workspace (``workspace_write``).
WRITE_ROLES = ("owner", "contributor")


class Refused(Exception):
    """A queued request that may no longer start; ``code`` is a key of ``FAILURE_REASONS``."""

    def __init__(self, code: str) -> None:
        assert code in FAILURE_REASONS
        super().__init__(code)
        self.code = code


class KeysUnavailable(Exception):
    """Identity could not say whether a key is live."""


class IdentityApiKeys:
    """Reads ``GET /internal/users/{id}/api-keys/{key_id}`` on identity's admin-api (internal tier)."""

    def __init__(self, admin_api_url: str, internal_secret: str, timeout_s: float = 5.0) -> None:
        self._url = admin_api_url.rstrip("/")
        self._secret = internal_secret
        self._timeout = timeout_s

    async def is_active(self, user_id: int, key_id: int) -> bool:
        import httpx

        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                r = await client.get(f"{self._url}/internal/users/{int(user_id)}/api-keys/{int(key_id)}",
                                     headers={"X-Internal-Secret": self._secret})
        except Exception as e:  # noqa: BLE001 — any transport fault is "unknown", never "live"
            raise KeysUnavailable(type(e).__name__) from e
        if r.status_code != 200:
            raise KeysUnavailable(f"identity answered {r.status_code}")
        body = r.json()
        if not isinstance(body, dict) or not isinstance(body.get("active"), bool):
            raise KeysUnavailable("identity answered no state")
        return body["active"]


class NoApiKeys:
    """A deployment without an identity edge: no key can be confirmed live."""

    async def is_active(self, user_id: int, key_id: int) -> bool:
        raise KeysUnavailable("ADMIN_API_URL / INTERNAL_API_SECRET are not set")


def api_keys_from_env() -> Any:
    url = (os.getenv("ADMIN_API_URL") or "").strip()
    secret = os.getenv("INTERNAL_API_SECRET") or ""
    return IdentityApiKeys(url, secret) if url and secret else NoApiKeys()


async def check_key(keys: Any, user_id: int, key_id: Any) -> None:
    """At admit, the API key that queued the request must still be live, read now from identity.
    Revoked or expired (or no key recorded): ``Refused``. Identity unreadable: ``StillQueued``."""
    if not isinstance(key_id, int) or isinstance(key_id, bool) or key_id <= 0:
        raise Refused("api_key_revoked")
    try:
        active = await keys.is_active(user_id, key_id)
    except KeysUnavailable as e:
        raise StillQueued(f"API key state unreadable: {e}") from e
    if not active:
        raise Refused("api_key_revoked")


async def check_workspace(roles: Any, user_id: int, workspace_id: Optional[str]) -> None:
    """At admit, the requester must still be able to write to the meeting's workspace, read now from
    identity. Not a member or read-only: ``Refused``. Identity unreadable: ``StillQueued``."""
    if not workspace_id:
        return
    from vexa_meeting_api.bots.lifecycle.reconfigure import RoleUnavailable

    try:
        role = await roles.role_of(user_id, workspace_id)
    except RoleUnavailable as e:
        raise StillQueued(f"workspace membership unreadable: {e}") from e
    if role not in WRITE_ROLES:
        raise Refused("workspace_access_lost")


class StillQueued(Exception):
    """The queued request has no room yet (its account is at its ceiling, or the runtime is full)."""
