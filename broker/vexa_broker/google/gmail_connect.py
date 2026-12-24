"""Connect, expire and revoke for the brain's Gmail Grants.

Connect: the person presses connect on a Grant they wrote. brain-api forwards
`POST /api/connections/broker-grants/<gid>/connect` (the signed-in session only) to
`POST /api/broker-grants/<gid>/authorize` here, role human, actor = that person. The answer is
Google's consent URL (exactly the Grant's scope, `login_hint` = the mailbox, prompt consent, PKCE,
a `vxc_` state so brain-api's one Google callback forwards it back). At the callback the code is
exchanged by brain_gmail.exchange_consent (scope must equal, account must be the mailbox, anything
else revokes at Google); only then is the credential kept under the Grant id and `grant_state
active` written on the Grant as the broker's own identity.

Follow (every 60 s): for every Grant whose credential is kept, read its states from the core. A
`revoked` or `expired` state, a Grant gone, or `expires` reached ends it here within a minute: the
credential is deleted, its tokens revoked at Google and its kept answers dropped; a time expiry
also writes `grant_state expired`.
"""
from __future__ import annotations

import base64
import hashlib
import re
import secrets
import threading
import time
from datetime import datetime, timezone
from typing import Callable


from . import brain_gmail as g
from ..connections.grants import CoreWriter, ended as _ended  # noqa: F401 — moved to grants.py for every Connection (step 8)
from ..obs import log_event

STATE_SECONDS = 600
INDEX = "gmail-grants-index"
STATES = "gmail-connect-states"           # {state hash: [at, actor]}: swept past 600 s, at most 5 per person
PENDING = "gmail-expire-pending"          # {gid: connection}: `expired` facts the core has not taken yet
MAX_STATES_PER_PERSON = 5
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def credential_path(gid: str) -> str:
    return "gmail-grant-" + gid


def _state_path(state: str) -> str:
    return "gmail-connect-" + hashlib.sha256(state.encode()).hexdigest()


def _check_consent_state(data: dict, asker: dict, error: str, code: str) -> None:
    if not data or time.time() - float(data.get("at", 0)) > STATE_SECONDS \
            or data.get("actor") != asker.get("actor") or data.get("session") != str(asker.get("session", "")) \
            or asker.get("role") != "human":
        raise g.Refused("consent_state")
    if error or not isinstance(code, str) or not code or len(code) > 2048:
        raise g.Refused("consent_refused")


class GrantConnect:
    def __init__(self, broker, *, boxes: dict, broker_id: str, grants, writer: CoreWriter, kept,
                 token_transport=None, gmail_transport=None,
                 now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)):
        self.b, self.boxes, self.broker_id, self.grants, self.writer, self.kept = \
            broker, boxes, broker_id, grants, writer, kept
        self.token_transport, self.gmail_transport, self.now = token_transport, gmail_transport, now
        self.refresh_lock = None     # the /request door's refresh lock (routes_request.Door), set when wired
        self._lock = threading.Lock()
        self._grant_locks: dict[str, threading.Lock] = {}

    def _grant_lock(self, gid: str) -> threading.Lock:
        with self._lock:
            return self._grant_locks.setdefault(gid, threading.Lock())

    # -- connect -----------------------------------------------------------------------------
    def _checked(self, gid: str, actor: str):
        """The Grant, readable for connect: written by this person, for a declared mailbox, of one
        kind of calls, not ended, not already active, expiring in the future and within 90 days."""
        if not isinstance(gid, str) or not _UUID.fullmatch(gid):
            raise g.Refused("grant_missing")
        grant, states = self.grants.fetch(gid)
        if grant is None or grant.get("id") != gid:
            raise g.Refused("grant_missing")
        body = grant.get("body")
        if not isinstance(body, dict) or body.get("kind") != "Grant" or not set(body) <= g.GRANT_FIELDS:
            raise g.Refused("grant_mismatch")
        if grant.get("by") != actor or body.get("person") != actor:
            raise g.Refused("grant_void")
        box = self.boxes.get(body.get("connection"))
        if box is None:
            raise g.Refused("undeclared_connection")
        calls = body.get("calls")
        g.scope_for(calls)
        if not isinstance(body.get("automation"), str) or not _UUID.fullmatch(body["automation"]):
            raise g.Refused("grant_mismatch")
        g._check_expiry(grant, body, self.now)
        if _ended(states):
            raise g.Refused("grant_inactive")
        if any(isinstance(s, dict) and (s.get("body") or {}).get("state") == "active" for s in states or []):
            raise g.Refused("grant_already_active")      # a new connect is a new Grant
        return grant, box, calls

    def authorize(self, gid: str, who: dict) -> dict:
        if who.get("role") != "human":
            raise g.Refused("person_only")
        grant, box, calls = self._checked(gid, who["actor"])
        state = "vxc_" + secrets.token_urlsafe(32)
        self._remember_state(state, who["actor"])
        verifier = secrets.token_urlsafe(64)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        self.b.store.put(_state_path(state), {"gid": gid, "verifier": verifier, "actor": who["actor"],
                                              "session": str(who.get("session", "")), "at": time.time()})
        url = g.authorize_url(calls=calls, client_id=self.b.google()["client_id"], redirect=self.b.redirect(),
                              state=state, challenge=challenge, mailbox=box)
        return {"authorize_url": url, "connection_id": gid}

    def _remember_state(self, state: str, actor: str) -> None:
        """Pending consents are swept past 600 s and capped per person, so presses never pile up."""
        with self._lock:
            rec = self.b.store.get(STATES)
            idx = rec.data.get("states") if rec else None
            idx = idx if isinstance(idx, dict) else {}
            now = time.time()
            for h in [h for h, v in idx.items() if now - v[0] > STATE_SECONDS]:
                self.b.store.delete("gmail-connect-" + h)
                idx.pop(h)
            mine = sorted((v[0], h) for h, v in idx.items() if v[1] == actor)
            while len(mine) >= MAX_STATES_PER_PERSON:
                _, h = mine.pop(0)
                self.b.store.delete("gmail-connect-" + h)
                idx.pop(h)
            idx[hashlib.sha256(state.encode()).hexdigest()] = [now, actor]
            self.b.store.put(STATES, {"states": idx})

    def owns(self, state) -> bool:
        return isinstance(state, str) and state.startswith("vxc_") and len(state) <= 100 \
            and self.b.store.get(_state_path(state)) is not None

    def complete(self, who: dict, state: str, code: str, error: str) -> dict:
        """The callback for a Gmail Grant state: one use, 600 s, the same person and session that
        started it; then the checked exchange; then the credential and `active`."""
        rec = self.b.store.get(_state_path(state))
        self.b.store.delete(_state_path(state))                 # one use, whatever happens next
        data = rec.data if rec else {}
        _check_consent_state(data, who, error, code)
        gid = data["gid"]
        with self._grant_lock(gid):                 # one consent per Grant at a time (two tabs)
            grant, box, calls = self._checked(gid, who["actor"])     # re-read: revoked or active meanwhile -> nothing
            with g.token_client(self.token_transport) as t, g.gmail_client(self.gmail_transport) as m:
                value = g.exchange_consent(code=code, verifier=data["verifier"], redirect=self.b.redirect(),
                                           client=self.b.google(), calls=calls, mailbox=box, token_http=t,
                                           gmail_http=m)
                try:
                    _, states = self.grants.fetch(gid)
                    if _ended(states) or any((s.get("body") or {}).get("state") == "active" for s in states):
                        raise g.Refused("grant_inactive")
                    self.b.store.put(credential_path(gid), {"value": value, "connection": box.connection})
                    self._index_add(gid, box.connection)
                    self.writer.add_fact(gid, {"kind": "grant", "state": "active",
                                               "at": self.now().strftime("%Y-%m-%dT%H:%M:%SZ")},
                                         "broker:" + box.connection)
                except Exception:
                    self._undo_write(gid, value, t)
                    raise
            # a revoke written while we exchanged sorts before our `active`: end it now, not in 60 s
            try:
                _, states = self.grants.fetch(gid)
                if _ended(states):
                    self.end(gid, why="revoked")
                    raise g.Refused("grant_inactive")
            except g.Failed:
                pass                                   # the follower and the /request check catch it
        log_event("gmail_grant_connected", fields={"connection": box.connection})
        return {"status": "connected", "connection_id": gid}

    def _undo_write(self, gid: str, value: dict, t) -> None:
        # nothing half-connected: revoke FIRST, then each cleanup step on its own. If the core
        # did commit `active` before a timeout, the Grant is dead (already active, no
        # credential): it fails closed, and a new Grant is the way back.
        for tok in (value.get("refresh_token"), value.get("access_token")):
            g.revoke_at_google(t, tok, why="connect_write")
        for step in (lambda: self.b.store.delete(credential_path(gid)), lambda: self._index_remove(gid)):
            try:
                step()
            except Exception:  # noqa: BLE001
                log_event("gmail_connect_cleanup_fault", level="warning", fields={})

    # -- follow --------------------------------------------------------------------------------
    def _index(self) -> dict:
        rec = self.b.store.get(INDEX)
        data = rec.data.get("grants") if rec else None
        return data if isinstance(data, dict) else {}

    def _index_add(self, gid, connection):
        with self._lock:
            idx = self._index()
            idx[gid] = connection
            self.b.store.put(INDEX, {"grants": idx})

    def _index_remove(self, gid):
        with self._lock:
            idx = self._index()
            if idx.pop(gid, None) is not None:
                self.b.store.put(INDEX, {"grants": idx})

    def end(self, gid: str, *, why: str) -> None:
        """Revoke its tokens at Google, delete the credential, drop its kept answers. Holds the
        door's refresh lock (when wired) so a refresh in flight cannot write the credential back."""
        lock = self.refresh_lock or threading.Lock()
        with lock:
            rec = self.b.store.get(credential_path(gid))
            value = (rec.data.get("value") if rec else None) or {}
            with g.token_client(self.token_transport) as t:
                for tok in (value.get("refresh_token"), value.get("access_token")):
                    g.revoke_at_google(t, tok, why=why)
            self.b.store.delete(credential_path(gid))
        self.kept.drop_grant(gid)
        self._index_remove(gid)
        log_event("gmail_grant_ended", fields={"reason": why})

    def _expired_fact(self, gid: str, connection: str, reason: str) -> None:
        """`expired` on the Grant; if the core does not take it now, it is kept and retried each tick."""
        try:
            self.writer.add_fact(gid, {"kind": "grant", "state": "expired",
                                       "at": self.now().strftime("%Y-%m-%dT%H:%M:%SZ"), "reason": reason[:200]},
                                 "broker:" + connection)
            ok = True
        except g.Failed:
            ok = False
        with self._lock:
            rec = self.b.store.get(PENDING)
            pend = rec.data.get("pending") if rec else None
            pend = pend if isinstance(pend, dict) else {}
            if ok and pend.pop(gid, None) is not None:
                self.b.store.put(PENDING, {"pending": pend})
            elif not ok and pend.get(gid) != [connection, reason[:200]]:
                pend[gid] = [connection, reason[:200]]
                self.b.store.put(PENDING, {"pending": pend})

    def tick(self) -> int:
        """One pass over every kept Grant; returns how many ended. A core that does not answer
        ends nothing (the /request door still checks the Grant on every call)."""
        ended = 0
        rec = self.b.store.get(PENDING)
        for gid, (connection, reason) in list(((rec.data.get("pending") if rec else None) or {}).items()):
            self._expired_fact(gid, connection, reason)
        for gid, connection in list(self._index().items()):
            try:
                grant, states = self.grants.fetch(gid)
            except g.Failed:
                continue
            if grant is None or _ended(states):
                self.end(gid, why="revoked" if grant is not None else "grant_gone")
                ended += 1
                continue
            try:
                expires = g._time((grant.get("body") or {}).get("expires"))
            except (ValueError, TypeError):
                expires = self.now()
            if self.now() >= expires:
                self.end(gid, why="expired")
                self._expired_fact(gid, connection, "expires reached")
                ended += 1
        return ended

    def expire_now(self, gid: str, reason: str) -> None:
        """invalid_grant or a widened refresh: `expired` on the Grant, then end it here."""
        connection = self._index().get(gid, "gmail")
        self.end(gid, why="expired")
        self._expired_fact(gid, connection, reason)

    def start(self, every: int = 60) -> threading.Thread:
        """The follower thread. The brain broker runs ONE process (one replica, uvicorn without
        workers: its SQLite state has one writer), so one follower reads and writes the index."""
        def loop():
            while True:
                try:
                    self.tick()
                except Exception:  # noqa: BLE001 — the follower never dies; the next pass tries again
                    log_event("gmail_follow_fault", level="warning", fields={})
                time.sleep(every)
        t = threading.Thread(target=loop, name="gmail-grant-follower", daemon=True)
        t.start()
        return t
