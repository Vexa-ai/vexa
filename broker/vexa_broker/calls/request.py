"""broker.v1 `POST /request`: one call of a Connection that the brain core names.

Mounted only in the brain route profile. No X-Vexa-Assertion: the request's own Ed25519 signature
(`Brain-Signature: ed25519=<base64url>` over the exact body bytes, the core's key) is its only
credential, checked here as a hook's is (`app._signed_in_the_call`). Then, in order:

1. the body is a broker.v1 `request` (closed object, uuids, v=1) and `sent_at` is within 60 s;
2. a kept answer for this request_id (24 h) is answered again and nothing is called; a call its pin names `unkept` has none and
   runs again;
3. the connection is one the broker read from the core (connections/catalog.py), the call one it lists, `as` a person with a Grant;
4. the Grant and ALL its grant_state facts are read from the core (`GrantSource`) and checked
   (connections/grants.py); the key is the one kept under that Grant id, or the person's own account that the request names;
5. the call is made by declared_call.py; ok is kept (encrypted, in the store), and refused when the service itself said it (KEPT). What
   was refused before the service was asked may be mended a minute later, by connecting for instance, so it is looked at anew;
   failed is never kept, nor any answer of an `unkept` call.

Answers carry fixed reason words, never a credential, an address or mail text; logs carry the call
name and the reason only.

One file, longer than most: the order of the checks is the protection, and here it can be read from the first to the last.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import re
import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable, Optional, Protocol

from fastapi import APIRouter

from ..google import providers
from ..connections import catalog as cx, grants as gr, own_address
from ..connections.core import Core, body_of
from ..connections.grants import Failed, Refused
from . import declared_call, mail_form, public as public_call, service as service_key
from ..door import pq_sig, signed
from ..outside.faults import UpstreamFault
from ..obs import log_event
from ..store import StoreUnavailable

PATH = "/request"
MAX_BODY = 128 * 1024                   # bytes of one question, a text to be sent with it
KEEP_SECONDS = 24 * 3600                # within a day the same number gets the same answer, and nothing is done twice
MAX_KEPT = 5000                         # answers kept for that, of everybody together. Past it the oldest goes
#: the refusals that a service gave to the question itself: asked again it would say the same
KEPT = {"provider_refused", "provider_not_allowed", "not_found", "gone", "answer_too_large", mail_form.UNCONFIRMED}
REQUEST_KEYS = {"v", "request_id", "connection", "call", "args", "as", "grant", "run_as", "cause", "relay", "sent_at"}
CAUSE_KEYS = {"automation", "rev", "item", "event", "depth"}


class GrantSource(Protocol):
    def fetch(self, grant_id: str) -> tuple[Optional[dict], list]:
        """(the Grant node {id, by, at, body}, ALL its grant_state facts newest first) or (None, [])."""

    def may_use(self, connection: str, person: str) -> bool:
        """may this person use the key of this Connection, which its owner shared: the core says it"""


def _core_not_found(r, node_id: str) -> bool:
    """the core's own answer that this node is not there (or not for this caller): JSON {error: not found, id: <the id>}"""
    try:
        a = r.json()
    except ValueError:
        return False
    return isinstance(a, dict) and a.get("error") == "not found" and a.get("id") == node_id


class CoreGrantSource(Core):
    """Reads a Grant from the brain core as the broker's own identity (api.v1 GET /v1/node/<id>), every page of its facts, filtered to
    grant_state facts."""

    def fetch(self, grant_id: str, strict: bool = False):
        """strict (connect/own_key.py): "gone" only on the core's own not-found for this id ({error: not found, id}); any other 404,
        such as an ingress during a roll, is Failed, so a follower destroys nothing on it"""
        if not signed.each(signed.UUID, grant_id):
            return None, []
        node, states, before = None, [], None
        for _ in range(20):
            data = self.object_at("/v1/node/" + grant_id, {"facts_limit": 200, **({"facts_before": before} if before else {})},
                                  (lambda r: _core_not_found(r, grant_id)) if strict else None)
            if data is None or data.get("ended"):       # the owner reads on what ended, and so does the Broker; but nobody acts by it
                return None, []
            if node is None:
                node = {"id": data.get("id"), "by": data.get("by"), "at": data.get("at"), "body": body_of(data)}
            facts = data.get("facts") or []
            if node["id"] != grant_id or node["body"] is None or not isinstance(facts, list):
                raise Failed("core_bad_answer", 30)
            states += [f for f in facts if isinstance(f, dict) and isinstance(f.get("body"), dict)
                       and f["body"].get("kind") == "grant"]
            before = data.get("facts_next")
            if not before:
                return node, states
        raise Failed("core_bad_answer", 30)          # more than 20 pages of facts: never a partial read

    def may_use(self, connection: str, person: str) -> bool:
        """the core's own word for this one person and this one Connection. Without a yes or a no of the core: Failed, and nothing is sent"""
        said = self.object_at("/v1/may-use/" + connection, {"as": person}, lambda r: _core_not_found(r, connection))
        if said is not None and type(said.get("may")) is not bool:
            raise Failed("core_unavailable", 30)
        return said is not None and said["may"]


class KeptAnswers:
    """ok and refused answers per request_id for 24 h, encrypted in the credential store
    (`brain-answer-<rid>`), with one index record for the sweep and for revoke. The index names an answer before it is written and
    until it is deleted, so a write that breaks off leaves nothing the sweep does not find."""

    INDEX = "brain-answers-index"

    def __init__(self, broker, clock: Callable[[], float] = time.time):
        self.b, self.clock = broker, clock
        self._lock = threading.Lock()

    def _index(self) -> dict:
        rec = self.b.store.get(self.INDEX)
        data = rec.data.get("kept") if rec else None
        return data if isinstance(data, dict) else {}

    def get(self, rid: str, fingerprint: str, account: Optional[str] = None) -> Optional[dict]:
        """The kept answer, or None: also when it was had with another account than the person has there now. A kept id whose request differs (another grant, connection,
        call, person, automation or args) is refused request_id_reused: never another's answer."""
        with self._lock:
            entry = self._index().get(rid)
            if not entry or self.clock() - entry[0] >= KEEP_SECONDS:
                return None
            rec = self.b.store.get("brain-answer-" + rid)
            if not rec:
                return None
            if rec.data.get("fingerprint") != fingerprint:
                raise Refused("request_id_reused")
            return rec.data.get("answer") if rec.data.get("account", account) == account else None

    def keep(self, rid: str, grant: str, answer: dict, fingerprint: str = "", account: Optional[str] = None) -> None:
        with self._lock:
            index = self._sweep(self._index())
            if len(index) >= MAX_KEPT:
                oldest = min(index, key=lambda k: index[k][0])
                self.b.store.delete("brain-answer-" + oldest)
                index.pop(oldest)
            index[rid] = [self.clock(), grant, account]
            self.b.store.put(self.INDEX, {"kept": index})
            self.b.store.put("brain-answer-" + rid, {"answer": answer, "fingerprint": fingerprint, "account": account})

    def _sweep(self, index: dict) -> dict:
        now = self.clock()
        for rid in [k for k, v in index.items() if now - v[0] >= KEEP_SECONDS]:
            self.b.store.delete("brain-answer-" + rid)
            index.pop(rid)
        return index

    def sweep(self) -> None:
        with self._lock:
            index = self._index()
            held = len(index)
            if len(self._sweep(index)) < held:
                self.b.store.put(self.INDEX, {"kept": index})

    def drop(self, rid: str) -> None:
        with self._lock:
            index = self._index()
            if index.pop(rid, None) is not None:
                self.b.store.delete("brain-answer-" + rid)
                self.b.store.put(self.INDEX, {"kept": index})

    def drop_grant(self, grant: str) -> None:
        self._drop(lambda entry: entry[1] == grant)

    def drop_account(self, account: str) -> None:
        self._drop(lambda entry: entry[2:] == [account])

    def _drop(self, ends: Callable[[list], bool]) -> None:
        with self._lock:
            index = self._index()
            for rid in [k for k, v in index.items() if ends(v)]:
                self.b.store.delete("brain-answer-" + rid)
                index.pop(rid)
            self.b.store.put(self.INDEX, {"kept": index})


def fingerprint(req: dict) -> str:
    """What a request_id stands for: its grant, connection, call, person, automation and args."""
    canon = json.dumps([req.get("grant"), req["connection"], req["call"], req["as"], req.get("run_as"), req["args"]],
                       sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canon.encode()).hexdigest()


def _head_bad(req) -> bool:
    if not isinstance(req, dict) or not {"v", "request_id", "connection", "call", "args", "as",
                                          "sent_at"} <= set(req) or not set(req) <= REQUEST_KEYS:
        return True
    if ("run_as" in req) != ("cause" in req) or ("run_as" not in req and req["as"] is None):
        return True
    return "relay" in req and (req["relay"] is not True or "run_as" in req or req["as"] is None)


def _ids_bad(req: dict) -> bool:
    people = () if req["as"] is None else (req["as"], req.get("grant"))
    return req["v"] != 1 or not signed.each(signed.UUID, req["request_id"], *people, *((req["run_as"],) if "run_as" in req else ())) \
        or not signed.each(signed.NAME, req["connection"], req["call"])


def _args_bad(args) -> bool:
    if not isinstance(args, dict) or len(args) > 32 or not signed.each(cx.ARG, *args) or any(cx.NOCOOKIE.search(k) for k in args):
        return True
    one = (str, int, float, bool, type(None))
    return not all(isinstance(v, one) or isinstance(v, list) and len(v) <= 64 and all(isinstance(x, one) for x in v) for v in args.values())


def _cause_bad(c) -> bool:
    return not isinstance(c, dict) or not {"automation", "rev", "item", "depth"} <= set(c) or not set(c) <= CAUSE_KEYS \
        or not isinstance(c.get("depth"), int) or isinstance(c.get("depth"), bool) or c["depth"] < 1


def _shape(req) -> str:
    """'' when req is a broker.v1 request (the shape the core's own check_request enforces). `run_as` and `cause` come together;
    both are left out only by the core's connections door, for the person in `as` under their grant. `sent_at` was read with the signature."""
    if _head_bad(req) or _ids_bad(req) or _args_bad(req["args"]):
        return "bad_request"
    if _cause_bad(req.get("cause", {"automation": "", "rev": 1, "item": "", "depth": 1})):
        return "bad_request"
    return ""


def open_shape(s, own_id: str, more: str) -> bool:
    """is it a broker.v1 call whose answer stays open (lines.py, file.py): its own id and the one field it may have beside a person's call"""
    need = {"v", own_id, "connection", "call", "args", "as", "grant", "sent_at"}
    return isinstance(s, dict) and need <= set(s) <= need | {more} and s["v"] == 1 and signed.each(signed.UUID, s[own_id], s["as"], s["grant"]) \
        and signed.each(signed.NAME, s["connection"], s["call"]) and not cx.CALL_SENDS.search(s["call"]) and not _args_bad(s["args"])


class SignInOver(Refused):
    """The service ended the sign-in itself, or gave nothing to renew it by: only the person can mend that, by signing in anew."""

    def __init__(self):
        super().__init__("account_reconnect")


class Door:
    def __init__(self, broker, *, core_public_key, broker_id: str, grants: GrantSource,
                 kept: KeptAnswers, cap: mail_form.DraftCap,
                 now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                 pq_mode: str = "off", pq_keys=()):
        self.b, self.pub, self.broker_id = broker, core_public_key, broker_id
        self.pq_mode, self.pq_keys = pq_mode, list(pq_keys)
        self.grants, self.kept, self.cap, self.now = grants, kept, cap, now
        self._state_lock = threading.Lock()
        self._in_flight: set[str] = set()
        self.heard = signed.Heard()
        self._swept = 0.0
        self.writer: Any = None           # grants.CoreWriter: writes a Grant's state into the core, as the broker itself
        self.connections: Any = None      # connections.Connections: the vouched Connections read from the core
        self.keys: Any = None             # grants.KeptKeys: persons' keys kept under their Grants' ids
        self.service_keys = ""       # the directory holding service Connections' own keys (calls/service.py); "": none, so each is refused
        self.sign_in: Any = None          # sign_in.SignIn: a Grant's sign-in for a Connection with a sign-in block
        self.hooks: Any = None            # connection_hooks.ConnectionHooks: the person's hook of a Connection, for a call's {hook.*} places
        self.e2e: Any = None              # e2e_account.E2EAccounts: the operator's end-to-end test accounts; None: off

    def verify(self, raw: bytes, header: str, pq: str = "") -> dict:
        from cryptography.exceptions import InvalidSignature

        decoded = signed.signature(header)
        try:
            self.pub.verify(decoded, raw)
        except InvalidSignature:
            raise PermissionError from None
        pq_sig.check(self.pq_mode, raw, pq, self.pq_keys)
        return self.heard.call(raw, decoded, self.now())

    def run(self, req: dict) -> dict:
        return self.run_listed(req, self._listed(req["connection"]))

    def _listed(self, name: str) -> dict:
        """The Connection of this name. That there is none is said only when the Brain was read lately: after a start it was not yet."""
        conn = self.connections.get(name) if self.connections is not None else None
        if conn is None and self.connections is not None and not self.connections.current():
            raise Failed("core_unavailable", 10)
        if conn is None:
            raise Refused("undeclared_connection")
        return conn

    def _relay(self, req, rid, failed):
        """the owner's relay door: a call the pin lists as a relay call, answered and never kept (no kept answer is
        read or written for it); its words are in no log line"""
        try:
            conn = self._listed(req["connection"])
            why = cx.relay_pinned(conn, req["call"])
            if why:
                raise Refused(why)
            answer = {"v": 1, "request_id": rid, "status": "ok", "answer": self.run_listed(req, conn)}
        except Refused as e:
            answer = {"v": 1, "request_id": rid, "status": "refused", "reason": e.reason}
        except Failed as e:
            answer = failed(e.reason, max(1, min(int(e.retry_after), 3600)))
        except StoreUnavailable:
            answer = failed("store_unavailable", 30)
        log_event("relay_answered", fields={"call": req["call"], "status": answer["status"], "reason": answer.get("reason", "")})
        return answer

    def run_listed(self, req, conn):
        """a call the Connection lists, as the person, under their Grant: else undeclared_call; every argument is one the call lists;
        the Grant and its states are read from the core and checked (grants.py); with no run_as the Grant's automation is not compared;
        the key is the one kept under the Grant's id; none kept: grant_inactive; the call is made by declared_call.call;
        the key is in no answer, log line or error."""
        if cx.service_pin(conn.get("name")) is not None:
            raise Refused("service_connection")           # it runs on its own key, through calls/service.py alone
        if cx.public_pin(conn.get("name")) is not None:
            raise Refused("public_connection")            # it runs with no key, through calls/public.py alone
        c = (conn.get("calls") or {}).get(req["call"])
        if not isinstance(c, dict):
            raise Refused("undeclared_call")
        if c.get("stream"):
            raise Refused("stream_call")
        why = cx.call_pinned(conn, req["call"])           # before any Grant read or key fetch (an OAuth token is not refreshed for it)
        if why:
            raise Refused(why)
        if getattr(self, "e2e", None) is not None:
            self.e2e.guard(req)                           # an e2e Grant's bot.start: the test person's own session only (e2e/account.py)
        if set(req["args"]) - set(c.get("args") or []) - ({"account"} if "credential" in conn else set()):
            raise Refused("undeclared_argument")
        if conn.get("auth") != "person":
            raise Refused("person_connection_only")        # this image serves persons' Grants only
        if req["as"] is None:
            raise Refused("grant_required")
        self.granted(req, conn)
        args = dict(req["args"])
        if "credential" in conn:                             # the key is the person's own account of that provider
            provider = conn["credential"]["provider"]
            account = self._account(req, conn)
            args.pop("account", None)
            try:
                if c.get("form") != "compose":
                    return self._by_account(req, conn, c, args, provider, account)
                key = self.account_key(req["as"], provider, account)
            except SignInOver:
                self._ended_there(req["grant"], conn["name"])
                raise
        else:
            if self.keys is None:
                raise Refused("grant_inactive")
            key = self.keys.get(req["grant"], conn["name"])
        if c.get("form") == "compose":
            return self._compose(req, conn, args, key)
        return declared_call.call(conn, req["call"], args, key, person=req["as"], hooks=self.hooks)

    def granted(self, req: dict, conn: dict) -> None:
        """the Grant this call names, read from the core with all its states, opens it; Refused otherwise, and where it has ended nothing answered under it stays"""
        grant, states = self.grants.fetch(req["grant"])
        if grant is None:
            raise Refused("grant_missing")
        try:
            gr.check(request=req, grant=grant, states=states, connection=conn, broker_id=self.broker_id, now=self.now())
        except Refused as e:
            if e.reason in ("grant_inactive", "grant_expired", "grant_void"):
                self.kept.drop_grant(req["grant"])
            raise

    def listed_open(self, s: dict, is_one: Callable[[dict], bool], is_none: str) -> tuple:
        """(connection, call) of a call whose answer stays open (lines.py, file.py), once everything checks; Refused(is_none) for a call
        that is not of that sort. A call it is bound to is held to the same pins and the same allow-list, before any key is read."""
        conn = self._listed(s["connection"])
        why = cx.person_pinned(conn)                      # a person's kept key goes only to a person's pinned Connection
        if why:
            raise Refused(why)
        c = (conn.get("calls") or {}).get(s["call"])
        if not isinstance(c, dict):
            raise Refused("undeclared_call")
        if not is_one(c):
            raise Refused(is_none)
        binds = list((c.get("bind") or {}).values())
        names = [s["call"], *(b.get("call") for b in binds)]
        why = cx.relay_pinned(conn, s["call"]) or next((w for w in (cx.call_pinned(conn, n) for n in names) if w), "")
        if why:
            raise Refused(why)
        if self.e2e is not None:
            for n in names:
                self.e2e.guard(dict(s, call=n))
        if set(s["args"]) - (set(c.get("args") or []) - {a for b in binds for a in (b.get("take") or {})}):
            raise Refused("undeclared_argument")          # a taken value is never the caller's
        self.granted(s, conn)
        return conn, c

    def _compose(self, req, conn, args, key):
        """a call that makes a draft: at most `drafts_an_hour` for each Grant, and at most once for each request. The request is
        kept as `check_drafts` before anything leaves, so a stop in between is never followed by a second draft; the mark goes when
        the draft was certainly not made, and the answer takes its place when it was"""
        if req.get("relay"):
            raise Refused("compose_call")
        rid, gid = req["request_id"], req["grant"]
        self.cap.take(gid, rid)
        try:
            self.kept.keep(rid, gid, {"v": 1, "request_id": rid, "status": "refused", "reason": mail_form.UNCONFIRMED}, fingerprint(req))
            log_event("mail_draft", fields={"grant": gid, "item": (req.get("cause") or {}).get("item", "")})
            return declared_call.call(conn, req["call"], args, key, person=req["as"], once=rid)
        except Refused as e:
            if e.reason != mail_form.UNCONFIRMED:
                self.kept.drop(rid)
                self.cap.give_back(gid, rid)
            raise
        except Failed:
            self.kept.drop(rid)
            self.cap.give_back(gid, rid)
            raise
        except StoreUnavailable:                             # the mark was not kept: nothing left
            self.cap.give_back(gid, rid)
            raise

    def _ended_there(self, grant: str, connection: str) -> None:
        """The Grant ends with the sign-in that it stood on, so that the Brain says so on its pages, and nothing answered under it is given again. While
        the core does not take it, the next call says it again."""
        try:
            self.kept.drop_grant(grant)
            self.writer.add_fact(grant, {"kind": "grant", "state": "expired", "at": self.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
                                         "reason": "the service ended the sign-in"}, "broker:" + connection)
        except (Failed, StoreUnavailable) as e:
            log_event("grant_end_not_written", level="warning", fields={"connection": connection, "reason": getattr(e, "reason", "store_unavailable")})

    def _by_account(self, req, conn, c, args, provider, account):
        """A call with the token of the person's account, at the address of their own company where the service has one for each. A token may be over before
        its time, and some do not say how long they are good: when it is not taken, it is renewed and the same is asked once more. Never a POST, for that may make a second one of what it makes; it is asked again under a number of its own"""
        kept = self.account_value(req["as"], provider, account)
        try:
            return declared_call.call(own_address.goes_to(conn, kept), req["call"], args, kept["access_token"], person=req["as"], hooks=self.hooks)
        except declared_call.KeyRefused:
            kept = self.account_value(req["as"], provider, account, not_taken=kept["access_token"])
            if c["method"] == "POST":
                raise
        try:
            return declared_call.call(own_address.goes_to(conn, kept), req["call"], args, kept["access_token"], person=req["as"], hooks=self.hooks)
        except declared_call.KeyRefused:                     # a new one is not taken either: only the person can mend that
            raise Refused("account_reconnect") from None

    def _account(self, req: dict, conn: dict):
        """The person's account this call goes out with: the one it names, or their only one there. None: none is needed, or there is none"""
        return (req["args"].get("account") or self._only_account(req["as"], conn["credential"]["provider"], conn["name"])) if "credential" in conn else None

    def _only_account(self, person: str, provider: str, connection: str):
        """The account they signed in with for this Connection: the brain sets it up under the Connection's name, and a new sign-in ends the one
        before it (activate_account_grant). None when there is none, or a second one: nobody chooses here."""
        found = self.b.sql("SELECT id FROM connections WHERE actor=? AND provider=? AND status='ready' AND label=?",
                           (person, provider, connection), rows=True)
        return found[0]["id"] if len(found) == 1 else None

    def account_key(self, person: str, provider: str, account) -> str:
        return self.account_value(person, provider, account)["access_token"]

    def _is_there(self, person: str, provider: str, account):
        """the row of this account, where it is theirs, ready, and of this provider"""
        return self.b.sql("SELECT * FROM connections WHERE id=? AND actor=? AND status='ready' AND provider=?", (account, person, provider), one=True)

    def _there(self, person: str, provider: str, account):
        if not isinstance(account, str) or not re.fullmatch(r"[a-f0-9]{32}", account):
            raise Refused("account_required")
        row = self._is_there(person, provider, account)
        if not row:
            raise Refused("account_unavailable")
        return row

    def account_value(self, person: str, provider: str, account, not_taken: str = "") -> dict:
        """What is kept of one of the person's accounts (a broker connection id; a person may have several of one provider):
        theirs, ready, of the Connection's provider, refreshed when near expiry, and when its token is the one that was `not_taken`: had
        another call renewed it meanwhile, that one is good, and is not renewed again. Anything else is `account_unavailable`, and
        nothing says whether the id exists for someone else. The token is in no answer, log line or error."""
        self._there(person, provider, account)             # before its lock is taken
        who = {"actor": person, "session": "", "role": "broker"}
        with self.b.connection_lock(account):
            row = self._there(person, provider, account)
            record = self.b.get(account, owner=person)
            value = (record.data.get("value") if record else None) or {}
            if not value.get("access_token"):
                raise Refused("account_unavailable")
            if not_taken and value["access_token"] == not_taken:
                value = {**value, "expires_at": 0}
            try:
                value = self.b.refreshed(who, account, dict(row), value, "declared_call")
            except providers.ProviderError as e:
                if getattr(e, "error", "") == "invalid_grant":
                    raise SignInOver from None
                # what we set up is wrong, or the Connections are not read yet: to sign in anew would mend nothing
                log_event("account_not_renewed", level="warning", fields={"connection": provider, "reason": getattr(e, "error", "") or "provider_error"})
                raise Failed("provider_unavailable", 30) from None
            except UpstreamFault:
                raise Failed("provider_unavailable", 30) from None
        return value

    def _own_body(self, gid: str, actor: str) -> tuple:
        grant, states = self.grants.fetch(gid)
        body = (grant or {}).get("body")
        if not grant or grant.get("id") != gid or not isinstance(body, dict) or body.get("kind") != "Grant":
            raise Refused("grant_missing")
        if grant.get("by") != actor or body.get("person") != actor:
            raise Refused("grant_void")
        return body, states

    def _live_states(self, body: dict, states) -> list:
        try:
            expires = gr.parse_time(body.get("expires"))
        except (ValueError, TypeError):
            raise Refused("grant_expired") from None
        if self.now() >= expires:
            raise Refused("grant_expired")
        sts = [s.get("body") or {} for s in states or [] if isinstance(s, dict)]
        if any(s.get("kind") == "grant" and s.get("state") in ("revoked", "expired") for s in sts):
            raise Refused("grant_inactive")
        return sts

    def activate_account_grant(self, gid: str, account: str, who: dict) -> dict:
        """A person's Grant on a Connection whose key is their own account of a provider (`credential`), made active by the broker once
        they hold a ready account of that provider: the core asks right after the account's consent, as that person (role human). The
        Grant must be theirs (written by them, naming them), on such a Connection, unexpired, not ended; the account theirs, ready and
        of that provider. Whatever they signed in with for this Connection before ends here: one that the service had ended, or whose time
        was past, is still among the ready ones. Already active: nothing written. Refused with a fixed word otherwise."""
        if who.get("role") != "human":
            raise Refused("person_only")
        actor = str(who["actor"])
        if not signed.each(signed.UUID, gid) or not (isinstance(account, str) and re.fullmatch(r"[a-f0-9]{32}", account)):
            raise Refused("grant_missing")
        body, states = self._own_body(gid, actor)
        conn = self.connections.get(body.get("connection")) if self.connections is not None else None
        provider = ((conn or {}).get("credential") or {}).get("provider")
        if not provider:
            raise Refused("undeclared_connection")
        sts = self._live_states(body, states)
        if not self.b.sql("SELECT 1 FROM connections WHERE id=? AND actor=? AND status='ready' AND provider=?",
                          (account, actor, provider), one=True):
            raise Refused("account_unavailable")
        for before in self.b.sql("SELECT id FROM connections WHERE actor=? AND provider=? AND status='ready' AND label=? AND id<>?",
                                 (actor, provider, conn["name"], account), rows=True):  # type: ignore[index]  # conn is set: provider was read from it
            self.b.end_account(who, before["id"])
        if not any(s.get("kind") == "grant" and s.get("state") == "active" for s in sts):
            self.writer.add_fact(gid, {"kind": "grant", "state": "active", "at": self.now().strftime("%Y-%m-%dT%H:%M:%SZ")},
                                 "broker:" + conn["name"])  # type: ignore[index]  # conn is set: provider was read from it
        if self.hooks is not None:                    # now the brain may call as the person: it starts what this account feeds
            self.hooks.account(actor, provider, account, "connected")
        if self.sign_in is not None:                  # broker.v1 says it of everybody who connects. Said again it is one Fact, by the id of the Grant
            self.sign_in.connect_event(gid, conn["name"], {"event_type": "grant.connected", "person": actor, "grant": gid, "account": account})  # type: ignore[index]
        return {"grant": gid, "state": "active"}

    def handle(self, raw: bytes, header: str, pq: str = ""):
        try:
            req = self.verify(raw, header, pq)
        except PermissionError:
            log_event("request_refused", level="warning", fields={"kind": "signature"})
            return {"detail": "Signature refused"}, 401
        why = _shape(req)
        if why:
            return {"detail": "Not a broker.v1 request"}, 400
        rid, fp = req["request_id"], fingerprint(req)
        with self._state_lock:
            if rid in self._in_flight:
                return {"v": 1, "request_id": rid, "status": "failed", "reason": "in_progress", "retry_after": 5}, 200
            self._in_flight.add(rid)
        try:
            return self._answer(req, rid, fp), 200
        finally:
            with self._state_lock:
                self._in_flight.discard(rid)

    def _answer(self, req, rid, fp):
        def failed(reason, after):
            return {"v": 1, "request_id": rid, "status": "failed", "reason": reason, "retry_after": after}
        if cx.service_pin(req["connection"]) is not None:
            return service_key.answer(self, req, rid, failed)
        if cx.public_pin(req["connection"]) is not None:
            return public_call.answer(self, req, rid, failed)   # keyless: no Grant, no key, status only
        if req.get("relay") is True:
            return self._relay(req, rid, failed)
        unkept = cx.unkept(req["connection"], req["call"])
        try:
            if time.monotonic() - self._swept > 600:       # the 10-minute sweep of kept answers
                self._swept = time.monotonic()
                self.kept.sweep()
            conn = self._listed(req["connection"])
            account = self._account(req, conn)
            kept = None if unkept else self.kept.get(rid, fp, account)
            if kept is not None:
                self.granted(req, conn)                    # it is given again only so long as the same might be asked anew
                if account is not None:
                    self._there(req["as"], conn["credential"]["provider"], account)
                return kept
        except Refused as e:                               # request_id_reused, or no Grant any more: never kept, never served
            return {"v": 1, "request_id": rid, "status": "refused", "reason": e.reason}
        except Failed as e:
            return failed(e.reason, max(1, min(int(e.retry_after), 3600)))
        except StoreUnavailable:
            return failed("store_unavailable", 30)
        keep = not unkept
        try:
            answer = {"v": 1, "request_id": rid, "status": "ok", "answer": self.run_listed(req, conn)}
        except Refused as e:
            keep = keep and e.reason in KEPT and not isinstance(e, declared_call.KeyRefused)      # a key is renewed, and then it is taken
            answer = {"v": 1, "request_id": rid, "status": "refused", "reason": e.reason}
        except Failed as e:
            answer = failed(e.reason, max(1, min(int(e.retry_after), 3600)))
        except StoreUnavailable:
            answer = failed("store_unavailable", 30)
        log_event("request_answered", fields={"call": req["call"], "status": answer["status"],
                                              "reason": answer.get("reason", "")})
        if keep and answer["status"] != "failed":
            try:
                with self.b.connection_lock(account) if account is not None else contextlib.nullcontext():      # not one that came while the account was ended
                    if account is None or self._is_there(req["as"], conn["credential"]["provider"], account):
                        self.kept.keep(rid, req.get("grant") or "", answer, fp, account)
            except StoreUnavailable:
                log_event("request_keep_failed", level="warning", fields={"call": req["call"]})
        return answer


def build(door: Door) -> APIRouter:
    return signed.door(PATH, MAX_BODY, lambda *call: signed.said(*door.handle(*call)))
