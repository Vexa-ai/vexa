"""e2e/account.py · the owner's end-to-end test account: a brain test person's meetings Grant made active with a production
test account's key.

Ask (POST /api/broker-grants/<gid>/e2e, role human, signed by the core's test door as the test person, body {owner}): refused
unless this deployment names its owner (VEXA_BROKER_E2E_OWNER, the owner's Person, the chart value the core reads too) and
the body's owner is that Person, and the Grant passes the sign-in's own checks (sign_in.SignIn._checked: written by this
person for themself, on a person's pinned Connection with a sign-in block, not ended, not active, within its life) on the one
Connection this deployment names (VEXA_BROKER_E2E_CONNECTION), with no key kept under it. The Grant's own `expires` is at most
TTL after it was written, so every use of it ends at that hour by grants.check_life whatever else happens. The answer is
`requested`; the account is asked for in the background.

Then (tick, every follower pass): the production test-account runner is asked for one account (runner.ask_create: one request
id, made once and kept, and the test person's id; nothing of the owner's), and its answer read (runner.reply). An answer is the
account's Vexa user id and its key; the key is held in memory for one call and kept exactly as a sign-in keeps one (sign_in.py
complete): KeptKeys.keep under the Grant, `active` written by the broker, then the connect event grant.connected with account =
the user id, which Meetings' VexaUserFromConnect files under the test person. No answer within REPLY_SECONDS (inside the runner's
own 10 minutes for requests and answers), a refusal, or an answer that is not kept: the runner is asked to delete what it made.

The end: a kept key ends at TTL after it was kept, when the follower ended it (Grant gone, revoked or expired), or at once when
the core asks before it erases the test person (the same route, body {owner, end: true}, as that test person: the delete button
or the core's hour sweep); either way the runner is asked to delete the test person's account in full (runner.ask_delete, by the
test person's id), and the entry is forgotten once that ask went out. An end asked before the account was kept: an answer that
comes after it is never kept, only deleted.

The guard (before the key is read), for a Grant in this index: no call with run_as (an automation, the calendar's join among
them, or a declared tool); bot.start and bot.stop only with neither run_as nor relay, which only the core's connections door
sends, for the test person's own credential (its browser session: the core refuses every other door into a marked test person,
test_e2e.marked); otherwise only reads of the account's own meetings, transcripts, recordings and limits (E2E_READS). Every other
call is refused: billing, bot accounts, auto-join, deletes, keys. The runner's cap of 1 bot is the account's own.

Nothing here logs or answers a key, a nonce or a user id; log lines carry an event word and counts only.
"""
from __future__ import annotations

import re
import secrets
import threading
import time
from typing import Any, Callable, Optional, Protocol

from ..connections import grants as gr
from ..connections.grants import Failed, Refused
from ..obs import log_event

INDEX = "e2e-grants"            # {grant id: {person, state, at, nonce, asked, kept_at, ended}}: this broker's e2e Grants
TTL = 3600                      # the account and its key end at most 1 h after they were made
REPLY_SECONDS = 540             # the one ask waits this long for the runner's answer: its CronJob runs each minute, and it drops
                                # requests and answers older than 10 minutes (one ask: a second would find the first's account live)
E2E_BOT = frozenset({"bot.start", "bot.stop"})              # the test person's own session only: no run_as, no relay
E2E_READS = frozenset({"meetings.list", "meeting.get", "meeting.participants", "transcript.get", "transcript.by_id",
                       "transcript.live", "recording.media", "account", "account.limit", "account.cap"})
GRANT_SLACK = 120               # the Grant's expires may be this much past TTL after it was written (clock skew), never more
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


class Runner(Protocol):
    """The production test-account runner, reached only through requests it picks up (it never reaches the broker)."""

    def ask_create(self, rid: str, person: str) -> None:
        """Ask for one end-to-end account for this test person, under request id rid (asking again under it is the same ask).
        Failed: try again later. Refused: the request was not taken."""

    def reply(self, rid: str, person: str) -> Optional[tuple[int, str]]:
        """(user id, key) of the account made for rid once the runner answered (the answer is deleted as it is read), else None.
        Refused: the runner refused, or its answer is not one. The key is never kept here."""

    def ask_delete(self, rid: str, person: str) -> None:
        """Ask for the deletion of this test person's account, with its meetings, transcripts and recordings. Failed: try again
        later. Refused: the request was not taken (the runner's own sweep deletes it within the hour)."""


class E2EAccounts:
    def __init__(self, broker, *, sign_in, keys: Any, grants, owner: str, connection: str, runner: Optional[Runner],
                 now: Callable[[], float] = time.time):
        self.b, self.sign_in, self.keys, self.grants = broker, sign_in, keys, grants
        self.owner, self.connection, self.runner, self.now = owner, connection, runner, now
        self._lock = threading.Lock()

    # -- the index -----------------------------------------------------------------------------
    def _index(self) -> dict:
        rec = self.b.store.get(INDEX)
        data = rec.data.get("grants") if rec else None
        return data if isinstance(data, dict) else {}

    def _put(self, idx: dict) -> None:
        self.b.store.put(INDEX, {"grants": idx})

    def is_e2e(self, gid) -> bool:
        return isinstance(gid, str) and gid in self._index()

    # -- the ask -------------------------------------------------------------------------------
    def start(self, gid: str, who: dict, body: Any) -> dict:
        if who.get("role") != "human":
            raise Refused("person_only")
        if self.runner is None or not self.owner:
            raise Refused("e2e_off")
        if not isinstance(body, dict) or body.get("owner") != self.owner or set(body) not in ({"owner"}, {"owner", "end"}):
            raise Refused("e2e_owner")
        if not isinstance(gid, str) or not _UUID.fullmatch(gid):
            raise Refused("grant_missing")
        if "end" in body:
            if body["end"] is not True:
                raise Refused("e2e_owner")
            return self.end(gid, who)
        grant, _ = self.grants.fetch(gid)
        gbody, conn = self.sign_in._checked(gid, who["actor"])
        if conn.get("name") != self.connection or gbody.get("connection") != self.connection:
            raise Refused("e2e_connection")
        try:
            written, expires = gr.parse_time(grant.get("at")), gr.parse_time(gbody.get("expires"))
        except (ValueError, TypeError, AttributeError):
            raise Refused("grant_expired") from None
        if (expires - written).total_seconds() > TTL + GRANT_SLACK:
            raise Refused("e2e_grant_too_long")          # the Grant itself ends every use at the hour
        if self.keys.has(gid):
            raise Refused("grant_already_active")
        with self._lock:
            idx = self._index()
            if gid in idx:
                raise Refused("e2e_already_asked")
            idx[gid] = {"person": who["actor"], "state": "asking", "at": self.now(), "nonce": ""}
            self._put(idx)
        log_event("e2e_asked", fields={})
        return {"status": "requested", "connection_id": gid}

    def end(self, gid: str, who: dict) -> dict:
        """the test person is being erased: its key ends now and its account is deleted on the next pass"""
        with self._lock:
            idx = self._index()
            e = idx.get(gid)
            if not isinstance(e, dict) or e.get("person") != who.get("actor"):
                raise Refused("grant_missing")
            if self.keys.has(gid):
                self.keys.end(gid, why="e2e_deleted")
            if e.get("state") == "kept":
                idx[gid] = dict(e, state="ending")
            elif e.get("state") == "waiting":
                idx[gid] = dict(e, ended=True)            # its answer, if one comes, is deleted, never kept
            elif e.get("state") == "asking" and e.get("nonce"):
                idx[gid] = dict(e, state="ending")        # the ask may have gone out: its account, if made, is deleted
            elif e.get("state") == "asking":
                idx.pop(gid, None)                        # never asked: nothing made
            self._put(idx)
        log_event("e2e_ended", fields={})
        return {"status": "ended", "connection_id": gid}

    # -- the guard -----------------------------------------------------------------------------
    def guard(self, req: dict) -> None:
        """a Grant in this index: only the calls an end-to-end account needs (the module's docstring); any other Grant: nothing"""
        if not self.is_e2e(req.get("grant")):
            return
        call = req.get("call")
        if "run_as" in req:
            why = "e2e_person_only"
        elif call in E2E_BOT:
            if not req.get("relay"):
                return
            why = "e2e_typed_link_only"
        elif call in E2E_READS:
            return
        else:
            why = "e2e_call_refused"
        log_event("e2e_call_refused", fields={"call": call if isinstance(call, str) else "", "reason": why})
        raise Refused(why)

    # -- the follower pass ---------------------------------------------------------------------
    def tick(self) -> None:
        if self.runner is None:
            return
        for gid, e in list(self._index().items()):
            try:
                self._step(gid, e, self.runner)
            except Failed:
                continue                                  # the runner or the core did not answer: the next pass tries again

    def _step(self, gid: str, e: dict, runner: Runner) -> None:
        now, state = self.now(), e.get("state")
        if state == "asking":
            if now - float(e.get("at", 0)) >= TTL:
                self._set(gid, dict(e, state="ending") if e.get("nonce") else None)
                log_event("e2e_given_up", fields={})
                return
            rid = e.get("nonce") or secrets.token_hex(16)
            if not e.get("nonce"):
                e = dict(e, nonce=rid)
                self._set(gid, e)                         # kept before the ask: a retry asks again under the same id
            try:
                runner.ask_create(rid, e["person"])
            except Refused:
                self._set(gid, None)                      # the request was not taken: nothing made
                log_event("e2e_given_up", fields={})
                return
            self._set(gid, dict(e, state="waiting", asked=now))
        elif state == "waiting":
            try:
                got = runner.reply(e["nonce"], e["person"])
            except Refused:
                self._set(gid, dict(e, state="ending"))   # refused, or not an answer: whatever was made is deleted
                log_event("e2e_not_kept", fields={})
                got = None
            else:
                if got is None and now - float(e.get("asked", now)) >= REPLY_SECONDS:
                    self._set(gid, dict(e, state="ending"))   # no answer: what the runner makes later is deleted
                    log_event("e2e_given_up", fields={})
            if got is not None:
                user_id, key = got
                try:
                    if e.get("ended"):
                        raise Refused("e2e_ended")
                    self._complete(gid, e["person"], user_id, key)
                except Refused:
                    del key
                    self._set(gid, dict(e, state="ending"))   # made but not kept: delete it now
                    log_event("e2e_not_kept", fields={})
                else:
                    del key
                    self._set(gid, dict(e, state="kept", kept_at=now))
        elif state == "kept":
            if now - float(e.get("kept_at", now)) >= TTL or not self.keys.has(gid):
                if self.keys.has(gid):
                    self.keys.end(gid, why="e2e_hour")
                self._set(gid, dict(e, state="ending"))
        cur = self._index().get(gid) or {}
        if cur.get("state") == "ending":
            if self.keys.has(gid):
                self.keys.end(gid, why="e2e_deleted")     # whatever path led here, no key outlives its account
            try:
                runner.ask_delete(secrets.token_hex(16), cur["person"])
            except Refused:
                log_event("e2e_delete_refused", level="warning", fields={})   # the runner's own sweep deletes it within the hour
            else:
                log_event("e2e_delete_asked", fields={})
            self._set(gid, None)

    def _set(self, gid: str, value: Optional[dict]) -> None:
        with self._lock:
            idx = self._index()
            if value is None:
                idx.pop(gid, None)
            else:
                idx[gid] = value
            self._put(idx)

    def _complete(self, gid: str, person: str, user_id, key: str) -> None:
        """sign_in.complete's three writes, for a key the runner made: kept under the Grant, `active`, the connect event."""
        if isinstance(user_id, bool) or not isinstance(user_id, int) or user_id <= 0:
            raise Refused("e2e_bad_reply")
        if not isinstance(key, str) or not key or len(key) > 4096:
            raise Refused("e2e_bad_reply")
        si = self.sign_in
        with si._grant_lock(gid):
            body, conn = si._checked(gid, person)
            if body.get("person") != person or self.keys.has(gid):
                raise Refused("grant_void")
            self.keys.keep(gid, conn["name"], key)
            try:
                si._write_active(gid, "broker:" + conn["name"])
            except Exception:
                self.keys.end(gid, why="e2e_not_kept")    # kept but not active: never left behind
                raise Refused("e2e_not_kept") from None
        log_event("grant_key_kept", fields={"connection": conn["name"]})
        if si.writer is not None:
            try:
                si.connect_event(gid, conn["name"], {"event_type": "grant.connected", "person": person, "grant": gid,
                                                     "account": user_id})
            except Exception:
                self.keys.end(gid, why="e2e_not_kept")    # active, but no account record for it: ended, and deleted below
                raise Refused("e2e_not_kept") from None


_NAME = re.compile(r"[a-z0-9][a-z0-9_.-]{0,63}")


def from_env(broker, env, door) -> Optional[E2EAccounts]:
    """VEXA_BROKER_E2E_OWNER (the owner's Person, a uuid) and VEXA_BROKER_E2E_CONNECTION (the meetings Connection's name):
    both or neither (neither: off, and the route answers 503, but while this broker's index still names an e2e Grant the guard
    holds for it). The runner is e2e_runner.from_env's; none configured: every ask is refused e2e_off."""
    owner = (env.get("VEXA_BROKER_E2E_OWNER") or "").strip()
    conn = (env.get("VEXA_BROKER_E2E_CONNECTION") or "").strip()
    if not owner and not conn:
        try:
            rec = broker.store.get(INDEX)
            left = bool(rec and isinstance(rec.data.get("grants"), dict) and rec.data["grants"])
        except Exception:                                 # unsure whether one is left: keep the guard
            left = True
        if left:
            return E2EAccounts(broker, sign_in=None, keys=None, grants=None, owner="", connection="", runner=None)   # guard only
        return None
    if not (_UUID.fullmatch(owner) and _NAME.fullmatch(conn)):
        raise ValueError("VEXA_BROKER_E2E_OWNER (a Person's uuid) and VEXA_BROKER_E2E_CONNECTION (a Connection's name) go together")
    if door.sign_in is None or door.keys is None:
        raise ValueError("VEXA_BROKER_E2E_OWNER needs the Connections collection (VEXA_CONNECTIONS_COLLECTION): it keeps keys as a sign-in does")
    from .runner import from_env as runner_from_env
    return E2EAccounts(broker, sign_in=door.sign_in, keys=door.keys, grants=door.grants, owner=owner, connection=conn,
                       runner=runner_from_env(broker, env))
