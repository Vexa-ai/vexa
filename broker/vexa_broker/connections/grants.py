"""grants.py · broker.v1 Grants for any Connection the broker reads.

The refusal every broker.v1 answer is made from (`failed` is core.py's), the Grant check, and the following of a kept key's Grant. Nothing
here is written for one Connection: a Connection is the body of a vouched Connection node (connections/catalog.py).

The check (broker.v1 "the broker checks the same before it uses a credential"): the Grant exists, was written by the person in
`as`, names this connection, covers the call, has not expired (and lives no longer than the connection's `grant_days`), and its
newest grant_state is `active`, written by the broker. Two may act under a Grant and no other: its automation, with its own
`run_as` (compared with the Grant's `automation`), and the core's connections door, with no `run_as` (nothing to compare).

Kept keys: a person's key for a Connection is kept in the store under the Grant's id (`grant-<id>`), never in a log, an answer or
a node. The follower (every 60 s) ends a kept key whose Grant is gone, revoked, expired, or past `expires`: the key is deleted and
the Grant's kept answers go. With a person's last key for a Connection ends the hook their calls of it made (`{hook.url}`): nobody is
left who asked for its events. A Grant that stands on the person's own account ends by the Fact `expired` when the service ends that
sign-in (calls/request.py); at `expires` no Fact is written, for whoever reads the Grant sees its time.
"""
from __future__ import annotations

import threading
from datetime import datetime, timedelta
from typing import Any, Callable, Optional

from ..door.signed import UUID as _UUID
from .core import Core, Failed

GRANT_FIELDS = frozenset({"kind", "connection", "person", "automation", "expires", "calls"})
MAX_DAYS = 365                      # a Grant lives at most so long, as in shared/contracts/broker/broker.schema.json#grant_days/maximum
INDEX = "grant-keys-index"          # {grant id: [connection name, person]}: the Grants whose key is kept


class Refused(Exception):
    """broker.v1 `refused`: it will never succeed as asked. `reason` is a fixed word, never input. `needs`: with `budget_exceeded`, which limit stands in
    the way and to what it is to be raised for this one question, {limit: "unit" | "month", cents}."""

    def __init__(self, reason: str, needs: Optional[dict] = None):
        super().__init__(reason)
        self.reason = reason
        self.said = {"reason": reason, **({"needs": needs} if needs else {})}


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


class CoreWriter(Core):
    """Writes one Fact on a Node as the Broker itself."""

    def add_fact(self, node: str, body: dict, source: str, *, once: bool = False) -> None:
        """once: the fact is one per (node, event id, writer) in the core; its 409 "already exists" counts as written."""
        r = self.ask("POST", "/v1/fact", json={"node": node, "body": body, "source": source})
        if r.status_code not in (200, 201) and not (once and r.status_code == 409):
            raise Failed("core_refused", 30)


class KeptKeys:
    """The persons' keys kept under their Grants' ids, and the pass that ends them."""

    def __init__(self, broker, *, grants, kept=None, now: Optional[Callable[[], datetime]] = None, pending=None):
        from datetime import timezone  # noqa: PLC0415
        self.b, self.grants, self.kept = broker, grants, kept
        self.now = now or (lambda: datetime.now(timezone.utc))
        self._lock = threading.Lock()
        self.pending = pending           # a callable run first on every pass (sign_in.SignIn.retry: connect events not yet taken)
        self.end_hook: Optional[Callable[[str, str], None]] = None      # connection_hooks.ConnectionHooks.end(person, connection); None: no hooks here

    def _index(self) -> dict:
        rec = self.b.store.get(INDEX)
        data = rec.data.get("grants") if rec else None
        return data if isinstance(data, dict) else {}

    def _of_person(self, gid: str, grant: Optional[dict]) -> None:
        """A key kept before the index named its person has the name of its Connection alone: whose it is, its Grant says."""
        with self._lock:
            idx = self._index()
            if grant is not None and isinstance(idx.get(gid), str) and isinstance(grant.get("by"), str):
                idx[gid] = [idx[gid], grant["by"]]
                self.b.store.put(INDEX, {"grants": idx})

    def keep(self, gid: str, connection: str, value: str, person: str) -> None:
        with self._lock:
            self.b.store.put(key_path(gid), {"value": value, "connection": connection})
            idx = self._index()
            idx[gid] = [connection, person]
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
        """The key goes first. The Grant leaves the index last: broken off before, the next pass ends what is left."""
        from ..obs import log_event  # noqa: PLC0415
        with self._lock:
            self.b.store.delete(key_path(gid))
            idx = self._index()
            whose, others = idx.get(gid), [idx[g] for g in idx if g != gid]
            # an index entry that is a name alone may be this person's too: its hook stays, and ends with that key
            if self.end_hook is not None and isinstance(whose, list) and whose not in others and whose[0] not in others:
                self.end_hook(whose[1], whose[0])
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
            self._of_person(gid, grant)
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
