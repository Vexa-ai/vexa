"""broker.v1 `POST /request` for the brain's Gmail connections.

Mounted only in the brain route profile. No X-Vexa-Assertion: the request's own Ed25519 signature
(`Brain-Signature: ed25519=<base64url>` over the exact body bytes, the core's key) is its only
credential, checked here like a hook's (`app.REQUEST_PATH`). Then, in order:

1. the body is a broker.v1 `request` (closed object, uuids, v=1) and `sent_at` is within 60 s;
2. a kept answer for this request_id (ok or refused, 24 h) is answered again and nothing is called;
3. the connection is a Connection the broker read from the core (connections.py; served first, through declared_call.py),
   or a declared Gmail mailbox, the call one of its four, `as` a person with a Grant;
4. the Grant and ALL its grant_state facts are read from the core (`GrantSource`) and checked
   (brain_gmail.check_grant); the credential is the one kept under that Grant id;
5. the call runs through the guarded client; ok and refused are kept (encrypted, in the store),
   failed never is.

Answers carry fixed reason words, never a credential, an address or mail text; logs carry the call
name and the reason only.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable, Optional, Protocol

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from . import brain_gmail as g, connections as cx, declared_call, grants as gr, pq_sig, providers, public_call, service_key
from .faults import UpstreamFault
from .obs import log_event
from .store import StoreUnavailable

PATH = "/request"
MAX_BODY = 128 * 1024
SKEW = 60
KEEP_SECONDS = 24 * 3600
MAX_KEPT = 5000
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_NAME = re.compile(r"[a-z0-9][a-z0-9_.-]{0,63}")
_ARG = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]{0,63}")
_TIME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})")
REQUEST_KEYS = {"v", "request_id", "connection", "call", "args", "as", "grant", "run_as", "cause", "relay", "sent_at"}
CAUSE_KEYS = {"automation", "rev", "item", "event", "depth"}


class GrantSource(Protocol):
    def fetch(self, grant_id: str) -> tuple[Optional[dict], list]:
        """(the Grant node {id, by, at, body}, ALL its grant_state facts newest first) or (None, [])."""


def _core_not_found(r, node_id: str) -> bool:
    """the core's own answer that this node is not there (or not for this caller): JSON {error: not found, id: <the id>}"""
    try:
        a = r.json()
    except ValueError:
        return False
    return isinstance(a, dict) and a.get("error") == "not found" and a.get("id") == node_id


class CoreGrantSource:
    """Reads a Grant from the brain core as the broker's own identity (api.v1 GET /v1/node/<id>),
    every page of its facts, filtered to grant_state facts. The token is read per use from a file,
    never logged; the core's address takes no redirect and no proxy."""

    def __init__(self, base: str, token_file: str, transport: Optional[httpx.BaseTransport] = None):
        self.base, self.token_file = base.rstrip("/"), token_file
        self._transport = transport

    def fetch(self, grant_id: str, strict: bool = False):
        """strict (own_keys.py): "gone" only on the core's own not-found for this id ({error: not found, id}); any other 404,
        such as an ingress during a roll, is Failed, so a follower destroys nothing on it"""
        if not _UUID.fullmatch(grant_id or ""):
            return None, []
        try:
            token = open(self.token_file, encoding="ascii").read().strip()
        except OSError:
            raise g.Failed("core_unavailable", 30) from None
        node, states, before = None, [], None
        with httpx.Client(transport=self._transport or httpx.HTTPTransport(), timeout=10, follow_redirects=False,
                          trust_env=False) as http:
            for _ in range(20):
                one = self._one(http, grant_id, token, before, strict)
                if one is None:
                    return None, []
                data, body = one
                if node is None:
                    if data.get("id") != grant_id:
                        raise g.Failed("core_bad_answer", 30)
                    node = {"id": data.get("id"), "by": data.get("by"), "at": data.get("at"), "body": body}
                facts = data.get("facts") or []
                if not isinstance(facts, list):
                    raise g.Failed("core_bad_answer", 30)
                states += [f for f in facts if isinstance(f, dict) and isinstance(f.get("body"), dict)
                           and f["body"].get("kind") == "grant"]
                before = data.get("facts_next")
                if not before:
                    return node, states
        raise g.Failed("core_bad_answer", 30)          # more than 20 pages of facts: never a partial read


    def _one(self, http, grant_id: str, bearer: str, before, strict: bool):
        """(data, body) of one read of the node, or None on the core's own not-found"""
        params = {"facts_limit": 200, **({"facts_before": before} if before else {})}
        try:
            r = http.get(f"{self.base}/v1/node/{grant_id}", params=params,
                         headers={"Authorization": "Bearer " + bearer})
        except httpx.HTTPError:
            raise g.Failed("core_unavailable", 30) from None
        if r.status_code == 404:
            if strict and not _core_not_found(r, grant_id):
                raise g.Failed("core_unavailable", 30)
            return None
        if r.status_code != 200:
            raise g.Failed("core_unavailable", 30)
        try:
            data = r.json()
            body = json.loads(data["body"]) if isinstance(data.get("body"), str) else data.get("body")
        except (ValueError, KeyError, TypeError, AttributeError):
            raise g.Failed("core_bad_answer", 30) from None
        return data, body


class KeptAnswers:
    """ok and refused answers per request_id for 24 h, encrypted in the credential store
    (`brain-answer-<rid>`), with one index record for the sweep and for revoke."""

    INDEX = "brain-answers-index"

    def __init__(self, broker, clock: Callable[[], float] = time.time):
        self.b, self.clock = broker, clock
        self._lock = threading.Lock()

    def _index(self) -> dict:
        rec = self.b.store.get(self.INDEX)
        data = rec.data.get("kept") if rec else None
        return data if isinstance(data, dict) else {}

    def get(self, rid: str, fingerprint: str) -> Optional[dict]:
        """The kept answer, or None. A kept id whose request differs (another grant, connection,
        call, person, automation or args) is refused request_id_reused: never another's answer."""
        with self._lock:
            entry = self._index().get(rid)
            if not entry or self.clock() - entry[0] >= KEEP_SECONDS:
                return None
            rec = self.b.store.get("brain-answer-" + rid)
            if not rec:
                return None
            if rec.data.get("fingerprint") != fingerprint:
                raise g.Refused("request_id_reused")
            return rec.data.get("answer")

    def keep(self, rid: str, grant: str, answer: dict, fingerprint: str = "") -> None:
        with self._lock:
            index = self._sweep(self._index())
            if len(index) >= MAX_KEPT:
                oldest = min(index, key=lambda k: index[k][0])
                self.b.store.delete("brain-answer-" + oldest)
                index.pop(oldest)
            self.b.store.put("brain-answer-" + rid, {"answer": answer, "fingerprint": fingerprint})
            index[rid] = [self.clock(), grant]
            self.b.store.put(self.INDEX, {"kept": index})

    def _sweep(self, index: dict) -> dict:
        now = self.clock()
        for rid in [k for k, v in index.items() if now - v[0] >= KEEP_SECONDS]:
            self.b.store.delete("brain-answer-" + rid)
            index.pop(rid)
        return index

    def sweep(self) -> None:
        with self._lock:
            self.b.store.put(self.INDEX, {"kept": self._sweep(self._index())})

    def drop_grant(self, grant: str) -> None:
        with self._lock:
            index = self._index()
            for rid in [k for k, v in index.items() if v[1] == grant]:
                self.b.store.delete("brain-answer-" + rid)
                index.pop(rid)
            self.b.store.put(self.INDEX, {"kept": index})


def credential_path(grant_id: str) -> str:
    return "gmail-grant-" + grant_id


def fingerprint(req: dict) -> str:
    """What a request_id stands for: its grant, connection, call, person, automation and args."""
    canon = json.dumps([req.get("grant"), req["connection"], req["call"], req["as"], req.get("run_as"), req["args"]],
                       sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canon.encode()).hexdigest()


def _no_constant(name):
    raise ValueError("no NaN or Infinity")


def _head_bad(req) -> bool:
    if not isinstance(req, dict) or not {"v", "request_id", "connection", "call", "args", "as",
                                          "sent_at"} <= set(req) or not set(req) <= REQUEST_KEYS:
        return True
    if ("run_as" in req) != ("cause" in req) or ("run_as" not in req and req["as"] is None):
        return True
    return "relay" in req and (req["relay"] is not True or "run_as" in req or req["as"] is None)


def _ids_bad(req: dict) -> bool:
    if req["v"] != 1 or not all(isinstance(req.get(k), str) and _UUID.fullmatch(req[k])
                                for k in ("request_id",) + (("run_as",) if "run_as" in req else ())):
        return True
    if not isinstance(req["connection"], str) or not _NAME.fullmatch(req["connection"]) \
            or not isinstance(req["call"], str) or not _NAME.fullmatch(req["call"]):
        return True
    if req["as"] is not None and not (isinstance(req["as"], str) and _UUID.fullmatch(req["as"])):
        return True
    return req["as"] is not None and not (isinstance(req.get("grant"), str) and _UUID.fullmatch(req["grant"]))


def _args_bad(args) -> bool:
    if not isinstance(args, dict) or len(args) > 32 or not all(isinstance(k, str) and _ARG.fullmatch(k)
                                                               and not re.search(r"(?i)cookie|session", k) for k in args):
        return True
    scalar = (str, int, float, bool, type(None))
    for v in args.values():
        if isinstance(v, list):
            if len(v) > 64 or not all(isinstance(x, scalar) for x in v):
                return True
        elif not isinstance(v, scalar):
            return True
    return False


def _cause_bad(c) -> bool:
    return not isinstance(c, dict) or not {"automation", "rev", "item", "depth"} <= set(c) or not set(c) <= CAUSE_KEYS \
        or not isinstance(c.get("depth"), int) or isinstance(c.get("depth"), bool) or c["depth"] < 1


def _shape(req) -> str:
    """'' when req is a broker.v1 request (the shape the core's own check_request enforces). `run_as` and `cause` come together;
    both are left out only by the core's connections door, for the person in `as` under their grant."""
    if _head_bad(req) or _ids_bad(req) or _args_bad(req["args"]):
        return "bad_request"
    if _cause_bad(req.get("cause", {"automation": "", "rev": 1, "item": "", "depth": 1})):
        return "bad_request"
    if not isinstance(req["sent_at"], str) or not _TIME.fullmatch(req["sent_at"]):
        return "bad_request"
    return ""


class Door:
    def __init__(self, broker, *, core_public_key, boxes: dict, broker_id: str, grants: GrantSource,
                 kept: KeptAnswers, cap: g.DraftCap, gmail_transport=None, token_transport=None,
                 now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                 pq_mode: str = "off", pq_keys=()):
        self.b, self.pub, self.boxes, self.broker_id = broker, core_public_key, boxes, broker_id
        self.pq_mode, self.pq_keys = pq_mode, list(pq_keys)
        self.grants, self.kept, self.cap, self.now = grants, kept, cap, now
        self.gmail_transport, self.token_transport = gmail_transport, token_transport
        self._refresh_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._in_flight: set[str] = set()
        self._seen_sigs: dict[str, float] = {}
        self._swept = 0.0
        self.connect: Any = None          # gmail_connect.GrantConnect, when connect is configured
        self.connections: Any = None      # connections.Connections: the vouched Connections read from the core
        self.keys: Any = None             # grants.KeptKeys: persons' keys kept under their Grants' ids
        self.service_keys = ""       # the directory holding service Connections' own keys (service_key.py); "": none, so each is refused
        self.sign_in: Any = None          # sign_in.SignIn: a Grant's sign-in for a Connection with a sign-in block
        self.hooks: Any = None            # connection_hooks.ConnectionHooks: the person's hook of a Connection, for a call's {hook.*} places
        self.e2e: Any = None              # e2e_account.E2EAccounts: the operator's end-to-end test accounts; None: off

    def verify(self, raw: bytes, header: str, pq: str = "") -> dict:
        from cryptography.exceptions import InvalidSignature  # noqa: PLC0415

        if not header.startswith("ed25519=") or len(raw) > MAX_BODY:
            raise PermissionError
        sig = header[8:]
        try:
            decoded = base64.urlsafe_b64decode(sig + "=" * (-len(sig) % 4))
            self.pub.verify(decoded, raw)
            pq_sig.check(self.pq_mode, raw, pq, self.pq_keys)
            req = json.loads(raw, parse_constant=_no_constant)
        except (InvalidSignature, ValueError, TypeError, PermissionError):
            raise PermissionError from None
        if not isinstance(req, dict) or not isinstance(req.get("sent_at"), str) or not _TIME.fullmatch(req["sent_at"]):
            raise PermissionError
        try:
            t = datetime.fromisoformat(req["sent_at"].replace("Z", "+00:00"))
        except ValueError:
            raise PermissionError from None
        if abs((self.now() - t).total_seconds()) > SKEW:
            raise PermissionError
        # the core signs every try afresh (a new sent_at): the same signature twice is a replay
        key = hashlib.sha256(decoded).hexdigest()
        now = time.monotonic()
        with self._state_lock:
            for k in [k for k, v in self._seen_sigs.items() if now - v > 2 * SKEW]:
                del self._seen_sigs[k]
            if key in self._seen_sigs:
                raise PermissionError
            self._seen_sigs[key] = now
        return req

    def credential(self, gid: str, calls) -> dict:  # type: ignore[return]  # `expire` is True when the lock block falls through
        rec = self.b.store.get(credential_path(gid))
        value = rec.data.get("value") if rec else None
        if not isinstance(value, dict):
            raise g.Refused("grant_inactive")
        if value.get("expires_at", 0) - time.time() > 30:
            return value
        with self._refresh_lock:
            rec = self.b.store.get(credential_path(gid))
            value = rec.data.get("value") if rec else None
            if not isinstance(value, dict):
                raise g.Refused("grant_inactive")
            if value.get("expires_at", 0) - time.time() > 30:
                return value
            try:
                with g.token_client(self.token_transport) as t:
                    fresh = g.refresh_checked(value=value, client=self.b.google(), calls=calls, token_http=t)
            except g.Refused as e:
                if e.reason == "grant_expired" and self.connect is not None:
                    expire = True
                else:
                    raise
            else:
                expire = False
                if self.b.store.get(credential_path(gid)) is None:     # ended meanwhile: never write it back
                    raise g.Refused("grant_inactive")
                self.b.store.put(credential_path(gid), {**rec.data, "value": fresh})
                return fresh
        if expire:
            self.connect.expire_now(gid, "refresh refused")   # outside the lock: end() takes it
            raise g.Refused("grant_expired")

    def run(self, req: dict) -> dict:
        conn = self.connections.get(req["connection"]) if self.connections is not None else None
        if conn is not None:                                 # a vouched Connection read from the core (connections.py)
            return self.run_listed(req, conn)
        box = self.boxes.get(req["connection"])
        if box is None:
            raise g.Refused("undeclared_connection")
        if req["call"] not in g.SCOPE_OF:
            raise g.Refused("undeclared_call")
        if req["as"] is None:
            raise g.Refused("grant_required")
        grant, states = self.grants.fetch(req["grant"])
        if grant is None:
            raise g.Refused("grant_missing")
        try:
            g.check_grant(request=req, grant=grant, states=states, boxes=self.boxes, broker_id=self.broker_id,
                          now=self.now())
        except g.Refused as e:
            if e.reason in ("grant_inactive", "grant_expired", "grant_void"):
                self.kept.drop_grant(req["grant"])          # an ended Grant's kept answers go at once
            raise
        calls = grant["body"]["calls"]
        value = self.credential(req["grant"], calls)
        if value.get("scope") != g.scope_for(calls):
            raise g.Refused("grant_scope")
        try:
            return self._call(req, box, value)
        except g.Failed as e:
            if e.reason == "token_expired":                  # Gmail said 401: refresh on the next try
                self.b.store.put(credential_path(req["grant"]), {"value": {**value, "expires_at": 0}})
            raise

    def _relay(self, req, rid, failed):
        """the owner's relay door (8 Dec 2026): a call the pin lists as a relay call, answered and never kept (no kept answer is
        read or written for it); its words are in no log line"""
        conn = self.connections.get(req["connection"]) if self.connections is not None else None
        try:
            if conn is None:
                raise g.Refused("undeclared_connection")
            why = cx.relay_pinned(conn, req["call"])
            if why:
                raise g.Refused(why)
            answer = {"v": 1, "request_id": rid, "status": "ok", "answer": self.run_listed(req, conn)}
        except g.Refused as e:
            answer = {"v": 1, "request_id": rid, "status": "refused", "reason": e.reason}
        except g.Failed as e:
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
            raise g.Refused("service_connection")           # it runs on its own key, through service_key.py alone
        if cx.public_pin(conn.get("name")) is not None:
            raise g.Refused("public_connection")            # it runs with no key, through public_call.py alone
        c = (conn.get("calls") or {}).get(req["call"])
        if not isinstance(c, dict):
            raise g.Refused("undeclared_call")
        if c.get("stream"):
            raise g.Refused("stream_call")
        why = cx.call_pinned(conn, req["call"])           # before any Grant read or key fetch (an OAuth token is not refreshed for it)
        if why:
            raise g.Refused(why)
        if getattr(self, "e2e", None) is not None:
            self.e2e.guard(req)                           # an e2e Grant's bot.start: the test person's own session only (e2e_account.py)
        if set(req["args"]) - set(c.get("args") or []) - ({"account"} if "credential" in conn else set()):
            raise g.Refused("undeclared_argument")
        if conn.get("auth") != "person":
            raise g.Refused("person_connection_only")        # this image serves persons' Grants only
        if req["as"] is None:
            raise g.Refused("grant_required")
        grant, states = self.grants.fetch(req["grant"])
        if grant is None:
            raise g.Refused("grant_missing")
        try:
            gr.check(request=req, grant=grant, states=states, connection=conn, broker_id=self.broker_id, now=self.now())
        except g.Refused as e:
            if e.reason in ("grant_inactive", "grant_expired", "grant_void"):
                self.kept.drop_grant(req["grant"])
            raise
        args = dict(req["args"])
        if "credential" in conn:                             # the key is the person's own account of that provider, named per request
            key = self.account_key(req["as"], conn["credential"]["provider"], args.pop("account", None))
        else:
            if self.keys is None:
                raise g.Refused("grant_inactive")
            key = self.keys.get(req["grant"], conn["name"])
        return declared_call.call(conn, req["call"], args, key, person=req["as"], hooks=self.hooks)

    def account_key(self, person: str, provider: str, account) -> str:
        """The access token of one of the person's accounts (a broker connection id; a person may have several of one provider):
        theirs, ready, of the Connection's provider, refreshed when near expiry. Anything else is `account_unavailable`, and
        nothing says whether the id exists for someone else. The token is in no answer, log line or error."""
        if not isinstance(account, str) or not re.fullmatch(r"[a-f0-9]{32}", account):
            raise g.Refused("account_required")
        who = {"actor": person, "session": "", "role": "broker"}
        with self.b.lock:
            row = self.b.sql("SELECT * FROM connections WHERE id=? AND actor=? AND status='ready' AND provider=?",
                             (account, person, provider), one=True)
            if not row:
                raise g.Refused("account_unavailable")
            record = self.b.get(account, owner=person)
            value = (record.data.get("value") if record else None) or {}
            if not value.get("access_token"):
                raise g.Refused("account_unavailable")
            try:
                value = self.b.refreshed(who, account, dict(row), value, "declared_call")
            except providers.ProviderError:
                raise g.Refused("account_reconnect") from None
            except UpstreamFault:
                raise g.Failed("provider_unavailable", 30) from None
        return value["access_token"]

    def _own_body(self, gid: str, actor: str) -> tuple:
        grant, states = self.grants.fetch(gid)
        body = (grant or {}).get("body")
        if not grant or grant.get("id") != gid or not isinstance(body, dict) or body.get("kind") != "Grant":
            raise g.Refused("grant_missing")
        if grant.get("by") != actor or body.get("person") != actor:
            raise g.Refused("grant_void")
        return body, states

    def _live_states(self, body: dict, states) -> list:
        try:
            expires = g._time(body.get("expires"))
        except (ValueError, TypeError):
            raise g.Refused("grant_expired") from None
        if self.now() >= expires:
            raise g.Refused("grant_expired")
        sts = [s.get("body") or {} for s in states or [] if isinstance(s, dict)]
        if any(s.get("kind") == "grant" and s.get("state") in ("revoked", "expired") for s in sts):
            raise g.Refused("grant_inactive")
        return sts

    def activate_account_grant(self, gid: str, account: str, who: dict) -> dict:
        """A person's Grant on a Connection whose key is their own account of a provider (`credential`), made active by the broker once
        they hold a ready account of that provider: the core asks right after the account's consent, as that person (role human). The
        Grant must be theirs (written by them, naming them), on such a Connection, unexpired, not ended; the account theirs, ready and
        of that provider. Already active: nothing written. Refused with a fixed word otherwise."""
        if who.get("role") != "human":
            raise g.Refused("person_only")
        actor = str(who["actor"])
        if not (isinstance(gid, str) and _UUID.fullmatch(gid)) or not (isinstance(account, str) and re.fullmatch(r"[a-f0-9]{32}", account)):
            raise g.Refused("grant_missing")
        body, states = self._own_body(gid, actor)
        conn = self.connections.get(body.get("connection")) if self.connections is not None else None
        provider = ((conn or {}).get("credential") or {}).get("provider")
        if not provider:
            raise g.Refused("undeclared_connection")
        sts = self._live_states(body, states)
        if not self.b.sql("SELECT 1 FROM connections WHERE id=? AND actor=? AND status='ready' AND provider=?",
                          (account, actor, provider), one=True):
            raise g.Refused("account_unavailable")
        if not any(s.get("kind") == "grant" and s.get("state") == "active" for s in sts):
            self.connect.writer.add_fact(gid, {"kind": "grant", "state": "active", "at": self.now().strftime("%Y-%m-%dT%H:%M:%SZ")},
                                         "broker:" + conn["name"])  # type: ignore[index]  # conn is set: provider was read from it
        if self.hooks is not None:                    # now the brain may call as the person: it starts what this account feeds
            self.hooks.account(actor, provider, account, "connected")
        return {"grant": gid, "state": "active"}

    def _call(self, req, box, value):
        with g.gmail_client(self.gmail_transport) as http:
            call = req["call"]
            if call == "gmail.history.list":
                return g.history_list(http, value, req["args"])
            if call == "gmail.messages.list":
                return g.messages_list(http, value, req["args"])
            if call == "gmail.messages.get":
                return g.messages_get(http, value, req["args"], mailbox=box)
            log_event("gmail_draft", fields={"grant": req["grant"], "item": req["cause"].get("item")})
            return g.drafts_create(http, value, req["args"], request_id=req["request_id"], grant_id=req["grant"],
                                   cap=self.cap)

    def handle(self, raw: bytes, header: str, pq: str = ""):
        try:
            req = self.verify(raw, header, pq)
        except PermissionError:
            log_event("request_refused", level="warning", fields={"kind": "signature"})
            return 401, {"detail": "Signature refused"}
        why = _shape(req)
        if why:
            return 400, {"detail": "Not a broker.v1 request"}
        rid, fp = req["request_id"], fingerprint(req)
        with self._state_lock:
            if rid in self._in_flight:
                return 200, {"v": 1, "request_id": rid, "status": "failed", "reason": "in_progress", "retry_after": 5}
            self._in_flight.add(rid)
        try:
            return 200, self._answer(req, rid, fp)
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
        try:
            if time.monotonic() - self._swept > 600:       # the 10-minute sweep of kept answers
                self._swept = time.monotonic()
                self.kept.sweep()
            kept = self.kept.get(rid, fp)
            if kept is not None:
                return kept
        except g.Refused as e:                               # request_id_reused: never kept, never served
            return {"v": 1, "request_id": rid, "status": "refused", "reason": e.reason}
        except StoreUnavailable:
            return failed("store_unavailable", 30)
        try:
            answer = {"v": 1, "request_id": rid, "status": "ok", "answer": self.run(req)}
        except g.Refused as e:
            answer = {"v": 1, "request_id": rid, "status": "refused", "reason": e.reason}
        except g.Failed as e:
            answer = failed(e.reason, max(1, min(int(e.retry_after), 3600)))
        except StoreUnavailable:
            answer = failed("store_unavailable", 30)
        log_event("request_answered", fields={"call": req["call"], "status": answer["status"],
                                              "reason": answer.get("reason", "")})
        # already_drafted means an earlier try's answer was not kept: never keep a refusal for it
        if answer["status"] != "failed" and answer.get("reason") != "already_drafted":
            try:
                self.kept.keep(rid, req.get("grant") or "", answer, fp)
            except StoreUnavailable:
                log_event("request_keep_failed", level="warning", fields={"call": req["call"]})
        return answer


def connect_router(broker, connect, sign_in=None, grants=None, door=None) -> APIRouter:
    """POST /api/broker-grants/{gid}/authorize: the signed-in person (role human, via brain-api's
    connect door) starts the consent of a Grant they wrote. 503 when connect is not configured.
    A Grant on a vouched Connection with a sign-in block starts there (sign_in.py); any other Grant starts Gmail's own consent
    (gmail_connect.py), as before."""
    router = APIRouter()

    @router.post("/api/broker-grants/{gid}/authorize")
    def authorize(gid: str, request: Request):
        who = broker.identity(request, {"human"})
        return _authorize(gid, who)

    def _authorize(gid, who):
        if connect is None and sign_in is None:
            return JSONResponse({"detail": "No request door configured"}, 503)
        try:
            if sign_in is not None and grants is not None:
                grant, _ = grants.fetch(gid) if isinstance(gid, str) and _UUID.fullmatch(gid) else (None, [])
                if isinstance(grant, dict) and sign_in.handles((grant.get("body") or {}).get("connection")):
                    return sign_in.start(gid, who)
            if connect is None:
                raise g.Refused("undeclared_connection")
            return connect.authorize(gid, who)
        except g.Refused as e:
            return JSONResponse({"detail": "This grant cannot be connected", "reason": e.reason}, 409)
        except g.Failed:
            return JSONResponse({"detail": "Try again later", "reason": "core_unavailable"}, 503)

    @router.post("/api/broker-grants/{gid}/e2e")
    async def e2e_ask(gid: str, request: Request):
        """the core's test door, as the test person (role human): that person's meetings Grant gets a production test account's
        key (e2e_account.py). 503 when this deployment has none configured."""
        who = broker.identity(request, {"human"})
        e2e = getattr(door, "e2e", None) if door is not None else None
        if e2e is None:
            return JSONResponse({"detail": "No end-to-end test accounts here", "reason": "e2e_off"}, 503)
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return e2e.start(gid, who, body)
        except g.Refused as e:
            return JSONResponse({"detail": "This grant cannot get a test account", "reason": e.reason}, 409)
        except g.Failed:
            return JSONResponse({"detail": "Try again later", "reason": "core_unavailable"}, 503)

    @router.post("/api/connections/{account}/grant")
    async def account_grant(account: str, request: Request):
        """{grant: <id>}: the person's Grant on a Connection keyed by their own accounts, made active (Door.activate_account_grant)"""
        who = broker.identity(request, {"human"})
        if door is None or door.connect is None:
            return JSONResponse({"detail": "No request door configured"}, 503)
        try:
            body = await request.json()
        except ValueError:
            body = None
        gid = body.get("grant") if isinstance(body, dict) and set(body) == {"grant"} else None
        try:
            return door.activate_account_grant(gid, account, who)
        except g.Refused as e:
            return JSONResponse({"detail": "This grant cannot be made active", "reason": e.reason}, 409)
        except g.Failed:
            return JSONResponse({"detail": "Try again later", "reason": "core_unavailable"}, 503)

    return router


def unconfigured() -> APIRouter:
    """The brain profile without the door's settings: /request exists and refuses, nothing else."""
    router = APIRouter()

    @router.post(PATH)
    def request_door():
        return JSONResponse({"detail": "No request door configured"}, 503, headers={"Cache-Control": "no-store"})

    return router


def _core_key(path: str):
    from cryptography.hazmat.primitives import serialization  # noqa: PLC0415
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey  # noqa: PLC0415

    try:
        key = serialization.load_pem_public_key(open(path, "rb").read())
    except (OSError, ValueError):
        raise ValueError("VEXA_BROKER_CORE_PUBLIC_KEY_FILE: not a readable public key") from None
    if not isinstance(key, Ed25519PublicKey):
        raise ValueError("VEXA_BROKER_CORE_PUBLIC_KEY_FILE: not an Ed25519 public key")
    return key


def _pq_keys(env, pq_mode: str) -> list:
    pq_env = "VEXA_BROKER_CORE_PQ_PUBLIC_KEY_FILE"        # the core's ML-DSA-65 keys, current and next (pq_sig.py)
    pq_file = (env.get(pq_env) or "").strip()
    try:
        pq_keys = pq_sig.read_keys(pq_file) if pq_file else []
    except ValueError:
        raise ValueError(pq_env + ": not ML-DSA-65 public keys") from None
    if pq_mode == "require" and not pq_keys:
        raise ValueError("VEXA_PQ_MODE=require needs " + pq_env)
    return pq_keys


def door_from_env(broker, env, pq_mode: str = "off") -> Optional["Door"]:
    """The door's four settings, all or none (none: /request answers 503). A partial set stops the boot. When the
    deployment declares hook facts (VEXA_BROKER_HOOK_FACTS), the core's address and token are theirs too,
    so those two alone are not a partial door. VEXA_BROKER_GMAIL_MAILBOXES is not one of the four: unset means
    no Gmail mailboxes (a Gmail call answers refused `undeclared_connection`); set, it must parse or the boot stops;
    set with no door, it is a partial set. pq_mode is settings.pq_mode: VEXA_PQ_MODE is read once, by settings.load."""
    names = ("VEXA_BROKER_CORE_PUBLIC_KEY_FILE", "VEXA_BROKER_IDENTITY", "VEXA_BROKER_CORE_URL",
             "VEXA_BROKER_CORE_TOKEN_FILE")
    vals = {n: (env.get(n) or "").strip() for n in names}
    raw_boxes = (env.get("VEXA_BROKER_GMAIL_MAILBOXES") or "").strip()
    door_only = names[:2] if (env.get("VEXA_BROKER_HOOK_FACTS") or "").strip() else names
    if not any(vals[n] for n in door_only):
        if raw_boxes:
            raise ValueError("VEXA_BROKER_GMAIL_MAILBOXES is set but the request door is not: it needs all of "
                             + ", ".join(names))
        return None
    if not all(vals.values()):
        raise ValueError("the request door needs all of " + ", ".join(names))
    key_file, broker_id, url, token_file = (vals[n] for n in names)
    key = _core_key(key_file)
    if not _UUID.fullmatch(broker_id):
        raise ValueError("VEXA_BROKER_IDENTITY: the broker's own node id (a uuid)")
    if not re.fullmatch(r"https?://[A-Za-z0-9.-]+(:\d{1,5})?", url):
        raise ValueError("VEXA_BROKER_CORE_URL: scheme://host[:port], nothing after it")
    pq_keys = _pq_keys(env, pq_mode)
    boxes = g.mailboxes(raw_boxes) if raw_boxes else {}
    from .gmail_connect import CoreWriter, GrantConnect  # noqa: PLC0415
    grants, kept = CoreGrantSource(url, token_file), KeptAnswers(broker)
    door = Door(broker, core_public_key=key, boxes=boxes, broker_id=broker_id, grants=grants, kept=kept,
                cap=g.DraftCap(), pq_mode=pq_mode, pq_keys=pq_keys)
    door.service_keys = (env.get("VEXA_BROKER_SERVICE_KEYS_DIR") or "").strip()
    door.connect = GrantConnect(broker, boxes=boxes, broker_id=broker_id, grants=grants,
                                writer=CoreWriter(url, token_file), kept=kept)
    door.connect.refresh_lock = door._refresh_lock
    collection = getattr(broker.settings, "connections_collection", "")
    if collection:                                  # the Collection that holds Connections (connections.py); unset: none read
        from .connections import Connections  # noqa: PLC0415
        from .sign_in import SignIn  # noqa: PLC0415
        door.connections = Connections(url, token_file, collection)
        door.keys = gr.KeptKeys(broker, grants=grants, kept=kept)
        door.sign_in = SignIn(broker, connections=door.connections, grants=grants, keys=door.keys,
                              client=broker.google, redirect=broker.redirect, writer=door.connect.writer,
                              broker_id=broker_id)
        door.keys.pending = door.sign_in.retry          # connect events the core did not take, on every follower pass
        hook_base = (env.get("VEXA_BROKER_HOOK_BASE") or "").strip()    # the public origin a Connection's sender posts to
        if hook_base:
            if not re.fullmatch(r"https://[A-Za-z0-9.-]+(:\d{1,5})?", hook_base):
                raise ValueError("VEXA_BROKER_HOOK_BASE: https://host[:port], nothing after it")
            from .connection_hooks import ConnectionHooks  # noqa: PLC0415
            door.hooks = broker.connection_hooks = ConnectionHooks(broker, hook_base)
        from .e2e_account import from_env as e2e_from_env  # noqa: PLC0415
        door.e2e = e2e_from_env(broker, env, door)
    return door


def build(door: Door) -> APIRouter:
    router = APIRouter()

    @router.post(PATH)
    async def request_door(request: Request):
        try:
            if int(request.headers.get("content-length") or 0) > MAX_BODY:
                return JSONResponse({"detail": "Body too large"}, 413, headers={"Cache-Control": "no-store"})
        except ValueError:
            return JSONResponse({"detail": "Bad length"}, 400, headers={"Cache-Control": "no-store"})
        raw: bytes | bytearray = bytearray()
        async for chunk in request.stream():
            raw += chunk
            if len(raw) > MAX_BODY:
                return JSONResponse({"detail": "Body too large"}, 413, headers={"Cache-Control": "no-store"})
        raw = bytes(raw)
        from starlette.concurrency import run_in_threadpool  # noqa: PLC0415
        status, body = await run_in_threadpool(door.handle, raw, request.headers.get("brain-signature", ""),
                                              request.headers.get("brain-signature-pq", ""))
        return JSONResponse(body, status, headers={"Cache-Control": "no-store"})

    return router
