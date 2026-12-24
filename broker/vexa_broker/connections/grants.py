"""grants.py · broker.v1 Grants for any Connection the broker reads (steps 7 and 8).

The two refusal classes every broker.v1 answer is made from, the Grant check, and the following of a kept key's Grant. Nothing
here is written for one Connection: a Connection is the body of a vouched Connection node (connections/catalog.py).

The check (broker.v1 "the broker checks the same before it uses a credential"): the Grant exists, was written by the person in
`as`, names this connection, covers the call, has not expired (and lives no longer than the connection's `grant_days`), and its
newest grant_state is `active`, written by the broker. Two may act under a Grant and no other: its automation, with its own
`run_as` (compared with the Grant's `automation`), and the core's connections door, with no `run_as` (nothing to compare).

Kept keys: a person's key for a Connection is kept in the store under the Grant's id (`grant-<id>`), never in a log, an answer or
a node. The follower (every 60 s) ends a kept key whose Grant is gone, revoked, expired, or past `expires`: the key is deleted and
the Grant's kept answers go. The follower writes no `expired` fact on a general Grant in this image.
"""
from __future__ import annotations

import re
import threading
import time
from datetime import datetime, timedelta
from typing import Any, Callable, Optional

import httpx

_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
GRANT_FIELDS = frozenset({"kind", "connection", "person", "automation", "expires", "calls"})
MAX_DAYS = 365                      # broker.v1: a Grant lives at most 365 days
INDEX = "grant-keys-index"          # {grant id: connection name}: the Grants whose key is kept


class Refused(Exception):
    """broker.v1 `refused`: it will never succeed as asked. `reason` is a fixed word, never input."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class Failed(Exception):
    """broker.v1 `failed`: it might succeed later (network, timeout, 5xx, 429). Never kept."""

    def __init__(self, reason: str, retry_after: int = 60):
        super().__init__(reason)
        self.reason, self.retry_after = reason, retry_after


def key_path(grant_id: str) -> str:
    """Where a person's key for a Connection is kept: named by its Grant's id."""
    return "grant-" + grant_id


def parse_time(value) -> datetime:
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError
    t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if t.tzinfo is None:
        raise ValueError
    return t


def ended(states) -> bool:
    """Any `expired` or `revoked` ends a Grant for good (broker.v1: a new connect is a new Grant)."""
    return any(isinstance(s, dict) and isinstance(s.get("body"), dict)
               and s["body"].get("state") in ("revoked", "expired") for s in states or [])


def active_by(states, broker_id: str) -> bool:
    """The newest grant_state is `active`, written by the broker itself, and nothing ended it."""
    if not isinstance(states, list) or not states or not all(isinstance(x, dict) for x in states) or ended(states):
        return False
    sb = states[0].get("body")
    return isinstance(sb, dict) and sb.get("kind") == "grant" and sb.get("state") == "active" \
        and states[0].get("by") == broker_id


def grant_body(grant, *, gid: str, person: str) -> dict:
    """The Grant's body when it is a Grant written by `person` for themself; refused otherwise."""
    if not isinstance(grant, dict) or grant.get("id") != gid:
        raise Refused("grant_mismatch")
    body = grant.get("body")
    if not isinstance(body, dict) or body.get("kind") != "Grant" or not set(body) <= GRANT_FIELDS:
        raise Refused("grant_mismatch")
    if not isinstance(body.get("automation"), str) or not _UUID.fullmatch(body["automation"]):
        raise Refused("grant_mismatch")
    if grant.get("by") != person or body.get("person") != person:      # broker.v1: written by anyone else, void
        raise Refused("grant_void")
    return body


def check_life(grant: dict, body: dict, connection: dict, now: datetime) -> None:
    days: Any = connection.get("grant_days") if isinstance(connection.get("grant_days"), int) else MAX_DAYS
    try:
        written, expires = parse_time(grant.get("at")), parse_time(body.get("expires"))
    except (ValueError, TypeError):
        raise Refused("grant_expired") from None
    if expires > written + timedelta(days=min(days, MAX_DAYS)) or now >= expires:
        raise Refused("grant_expired")


def check_calls(body: dict, connection: dict, call: str) -> None:
    """The call is one the connection lists and the Grant covers; every call of one Grant needs the same from the sign-in."""
    listed = connection.get("calls") or {}
    calls = body.get("calls")
    if calls is not None:
        if not isinstance(calls, list) or not calls or any(not isinstance(c, str) or c not in listed for c in calls):
            raise Refused("grant_call_undeclared")
        if call not in calls:
            raise Refused("grant_call")
        named = calls
    else:
        named = list(listed)
    needs = {tuple(sorted((listed.get(c) or {}).get("needs") or [])) for c in named} | \
        {tuple(sorted((listed.get(call) or {}).get("needs") or []))}
    if len(needs) != 1:
        raise Refused("grant_mixed_calls")


def check(*, request: dict, grant: dict, states: list, connection: dict, broker_id: str, now: datetime) -> dict:
    """broker.v1's Grant check for a request or a stream call on a Connection the broker read. Returns the Grant's body."""
    if not isinstance(now, datetime) or now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    if request.get("connection") != connection.get("name"):
        raise Refused("undeclared_connection")
    call = request.get("call")
    if not isinstance(call, str) or call not in (connection.get("calls") or {}):
        raise Refused("undeclared_call")
    person, gid = request.get("as"), request.get("grant")
    if not all(isinstance(v, str) and _UUID.fullmatch(v) for v in (person, gid)):
        raise Refused("grant_required")
    run_as = request.get("run_as")
    if run_as is not None and not (isinstance(run_as, str) and _UUID.fullmatch(run_as)):
        raise Refused("grant_required")
    body = grant_body(grant, gid=gid, person=person)  # type: ignore[arg-type]  # both checked as str by the all(isinstance) above
    if body.get("connection") != connection.get("name"):
        raise Refused("grant_mismatch")
    if run_as is not None and body.get("automation") != run_as:    # the door's request has no run_as: nothing to compare
        raise Refused("grant_run_as")
    check_calls(body, connection, call)
    check_life(grant, body, connection, now)
    if not active_by(states, broker_id):
        raise Refused("grant_inactive")
    return body


class CoreWriter:
    """Appends one fact on a node as the broker's identity (api.v1 POST /v1/fact). No redirect,
    no proxy; the token file is read per use and never logged."""

    def __init__(self, base: str, token_file: str, transport: Optional[httpx.BaseTransport] = None):
        self.base, self.token_file, self._transport = base.rstrip("/"), token_file, transport

    def add_fact(self, node: str, body: dict, source: str, *, once: bool = False) -> None:
        """once: the fact is one per (node, event id, writer) in the core; its 409 "already exists" counts as written."""
        try:
            token = open(self.token_file, encoding="ascii").read().strip()
        except OSError:
            raise Failed("core_unavailable", 30) from None
        with httpx.Client(transport=self._transport or httpx.HTTPTransport(), timeout=10, follow_redirects=False,
                          trust_env=False) as http:
            try:
                r = http.post(self.base + "/v1/fact", json={"node": node, "body": body, "source": source},
                              headers={"Authorization": "Bearer " + token})
            except httpx.HTTPError:
                raise Failed("core_unavailable", 30) from None
        if once and r.status_code == 409:
            return
        if r.status_code not in (200, 201):
            raise Failed("core_refused", 30)


class KeptKeys:
    """The persons' keys kept under their Grants' ids, and the follower that ends them (step 8)."""

    def __init__(self, broker, *, grants, kept=None, now: Optional[Callable[[], datetime]] = None, pending=None):
        from datetime import timezone  # noqa: PLC0415
        self.b, self.grants, self.kept = broker, grants, kept
        self.now = now or (lambda: datetime.now(timezone.utc))
        self._lock = threading.Lock()
        self.pending = pending           # a callable run first on every pass (sign_in.SignIn.retry: connect events not yet taken)

    def _index(self) -> dict:
        rec = self.b.store.get(INDEX)
        data = rec.data.get("grants") if rec else None
        return data if isinstance(data, dict) else {}

    def keep(self, gid: str, connection: str, value: str) -> None:
        with self._lock:
            self.b.store.put(key_path(gid), {"value": value, "connection": connection})
            idx = self._index()
            idx[gid] = connection
            self.b.store.put(INDEX, {"grants": idx})

    def get(self, gid: str, connection: str) -> str:
        """The key kept under this Grant for this connection; none kept: grant_inactive."""
        rec = self.b.store.get(key_path(gid))
        data = rec.data if rec else {}
        value = data.get("value")
        if not isinstance(value, str) or not value or data.get("connection") != connection:
            raise Refused("grant_inactive")
        return value

    def has(self, gid: str) -> bool:
        return self.b.store.get(key_path(gid)) is not None

    def end(self, gid: str, *, why: str) -> None:
        from ..obs import log_event  # noqa: PLC0415
        with self._lock:
            self.b.store.delete(key_path(gid))
            idx = self._index()
            if idx.pop(gid, None) is not None:
                self.b.store.put(INDEX, {"grants": idx})
        if self.kept is not None:
            self.kept.drop_grant(gid)
        log_event("grant_key_ended", fields={"reason": why})

    def tick(self) -> int:
        """One pass over every kept key; returns how many ended. A core that does not answer ends nothing (every use of a key
        checks its Grant again)."""
        n = 0
        if self.pending is not None:
            self.pending()
        for gid in list(self._index()):
            try:
                grant, states = self.grants.fetch(gid)
            except Failed:
                continue
            if grant is None or ended(states):
                self.end(gid, why="revoked" if grant is not None else "grant_gone")
                n += 1
                continue
            try:
                expires = parse_time((grant.get("body") or {}).get("expires"))
            except (ValueError, TypeError):
                expires = self.now()
            if self.now() >= expires:
                self.end(gid, why="expired")
                n += 1
        return n

    def start(self, every: int = 60) -> threading.Thread:
        from ..obs import log_event  # noqa: PLC0415

        def loop():
            while True:
                try:
                    self.tick()
                except Exception:  # noqa: BLE001 — the follower never dies; the next pass tries again
                    log_event("grant_follow_fault", level="warning", fields={})
                time.sleep(every)
        t = threading.Thread(target=loop, name="grant-key-follower", daemon=True)
        t.start()
        return t
