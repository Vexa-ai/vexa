"""sign_in.py · a Grant's sign-in for any Connection with a sign-in block.

Start (POST /api/broker-grants/<gid>/authorize, role human, the person who wrote the Grant): the Grant is checked (written by this
person, a Connection the broker read, not ended, not active, within the Connection's longest life). The answer is the sign-in
address the Connection names (`sign_in.authorize`, one of the contract's list: catalog.SIGN_IN_AT) with the deployment's client, a
one-use `vxc_` state (so brain-api's return address passes it back), PKCE, and, when no call the Grant covers needs anything from
the sign-in, identity only (`openid email`) and no forced screen. No sign-in address is taken from a question of the core, and no
login_hint is sent.

Finish (the shared return address, connect/accounts.py): the state is one use, the minutes of the Setting connect_minutes, the same person and session; the code is
traded at Google's token address with the deployment's client, over google/token_client.py, by which nothing else can leave. The
identity it gives is read from the ID token that answer carries (got from the sign-in service itself, over TLS, by this broker:
OIDC Core 3.1.3.7); its audience must be the deployment's client. A sign-in that came back as another account than the block's
`signed_in` value keeps nothing. When the block names a `key` call, it is made with the ID token as its argument `id_token` and no
key, and the named field of its answer is kept as the person's key under the Grant's id (grants.KeptKeys). One sign-in for each
Grant at a time.

Then, as the broker's own identity (the account-record design; broker.v1
"The broker's own connect event"): `active` on the Grant; then one hook fact on the Connection's node, source
`broker:<connection>`, `{kind: hook, connection, event_id: "connect:<grant id>", body: {event_type: "grant.connected", person,
grant, account}}`. `person` is the actor of the signed call that started this sign-in, and it is the Grant's own `person` (else
nothing is written); `account` is the field the block's `key.account` names in the key call's answer, never anything from a page,
a redirect or a request parameter. A core that refuses `active`: the key is deleted, nothing half-connected. A connect event the
core does not take now is kept and written again on every follower pass; its replay is the core's 409, counted as written.

The ID token and the key are held in memory for one call; neither is in a log line, an answer, a page or a node. The client's id
and secret come from the deployment (VEXA_CONNECTIONS_GOOGLE_CLIENT_ID/SECRET, as today).

One file, longer than most: the start leaves a state that only the finish may use, and each check at the end answers to one at the start.
"""
from __future__ import annotations

import base64
import hashlib
import json
import secrets
import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable
from urllib.parse import urlencode

import httpx

from ..door.signed import UUID as _UUID
from ..google.token_client import TOKEN_URL, token_client
from ..connections import catalog as cx, grants as gr
from ..calls import declared_call
from ..connections.grants import Failed, Refused
from ..connections.limits import connect_seconds
from ..obs import log_event

STATE_PREFIX = "vxc_"                   # by it the Brain knows an answer as ours; that of one's own app begins otherwise (own_app.py)
STATES = "signin-states"                 # {state hash: [at, actor]}: swept when it is over, at most 5 per person
PENDING = "connect-events-pending"       # {grant id: [node, connection, body]}: connect events the core has not taken yet
MAX_STATES_PER_PERSON = 5               # sign-ins one person has begun and not finished. One more ends the oldest
IDENTITY = ("openid", "email")
KEY_ARG = "id_token"


def _state_path(state: str) -> str:
    return "signin-state-" + hashlib.sha256(state.encode()).hexdigest()


def claims_of(id_token) -> dict:
    """The claims of an ID token this broker got from the sign-in service itself (no second check of its signature: OIDC Core
    3.1.3.7, the token came over TLS from the token address). Malformed: refused."""
    try:
        part = id_token.split(".")[1]
        data = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    except (AttributeError, IndexError, ValueError):
        raise Refused("sign_in_refused") from None
    if not isinstance(data, dict):
        raise Refused("sign_in_refused")
    return data


def field(value, dotted: str):
    for p in dotted.split("."):
        if not isinstance(value, dict) or p not in value:
            return None
        value = value[p]
    return value


def _check_state(data: dict, asker: dict, error: str, code: str) -> None:
    if not data or time.time() - float(data.get("at", 0)) > connect_seconds() \
            or data.get("actor") != asker.get("actor") or data.get("session") != str(asker.get("session", "")) \
            or asker.get("role") != "human":
        raise Refused("consent_state")
    if error or not isinstance(code, str) or not code or len(code) > 2048:
        raise Refused("consent_refused")


def _key_pair(got, spec: dict):
    key = field(got, spec["field"])
    if not isinstance(key, str) or not key or len(key) > 4096:
        raise Failed("provider_bad_answer", 30)
    account = field(got, spec["account"]) if "account" in spec else None
    if "account" in spec and (isinstance(account, bool) or not isinstance(account, (str, int)) or account == ""):
        raise Failed("provider_bad_answer", 30)
    return key, account


class SignIn:
    def __init__(self, broker, *, connections, grants, keys: gr.KeptKeys, client: Callable[[], dict],
                 redirect: Callable[[], str], writer=None, broker_id: str = "", token_transport=None,
                 now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)):
        self.b, self.connections, self.grants, self.keys = broker, connections, grants, keys
        self.token_transport = token_transport          # tests only: under the guard of token_client
        self.writer, self.broker_id = writer, broker_id
        self.client, self.redirect, self.now = client, redirect, now
        self._lock = threading.Lock()
        self._grant_locks: dict[str, threading.Lock] = {}

    def _grant_lock(self, gid: str) -> threading.Lock:
        with self._lock:
            return self._grant_locks.setdefault(gid, threading.Lock())

    def _checked(self, gid: str, actor: str):
        if not isinstance(gid, str) or not _UUID.fullmatch(gid):
            raise Refused("grant_missing")
        grant, states = self.grants.fetch(gid)
        if grant is None:
            raise Refused("grant_missing")
        body = gr.grant_body(grant, gid=gid, person=actor)
        conn = self.connections.get(body.get("connection"))
        if not isinstance(conn, dict) or "sign_in" not in conn:
            raise Refused("undeclared_connection")
        why = cx.person_pinned(conn)                    # a person's id token goes only to a person's pinned Connection
        if why:
            raise Refused(why)
        if body.get("calls") is not None:
            listed = conn.get("calls") or {}
            if not isinstance(body["calls"], list) or not body["calls"] or any(c not in listed for c in body["calls"]):
                raise Refused("grant_call_undeclared")
        gr.check_life(grant, body, conn, self.now())
        if gr.ended(states):
            raise Refused("grant_inactive")
        if any(isinstance(s, dict) and (s.get("body") or {}).get("state") == "active" for s in states or []):
            raise Refused("grant_already_active")       # a new connect is a new Grant
        return body, conn

    def needs(self, body: dict, conn: dict) -> list:
        listed = conn.get("calls") or {}
        names: Any = body.get("calls") if body.get("calls") is not None else list(listed)
        return sorted({n for c in names for n in ((listed.get(c) or {}).get("needs") or [])})

    # -- start ----------------------------------------------------------------------------------
    def start(self, gid: str, who: dict) -> dict:
        if who.get("role") != "human":
            raise Refused("person_only")
        body, conn = self._checked(gid, who["actor"])
        needs = self.needs(body, conn)
        state = STATE_PREFIX + secrets.token_urlsafe(32)
        self._remember_state(state, who["actor"])
        verifier = secrets.token_urlsafe(64)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        self.b.store.put(_state_path(state), {"gid": gid, "verifier": verifier, "actor": who["actor"],
                                              "session": str(who.get("session", "")), "at": time.time()})
        args = {"client_id": self.client()["client_id"], "redirect_uri": self.redirect(), "response_type": "code",
                "scope": " ".join(list(IDENTITY) + needs), "state": state, "code_challenge": challenge,
                "code_challenge_method": "S256"}
        if needs:                                          # more than identity: the consent screen, and a credential to keep
            args.update({"access_type": "offline", "prompt": "consent"})
        return {"authorize_url": conn["sign_in"]["authorize"] + "?" + urlencode(args), "connection_id": gid}

    def _remember_state(self, state: str, actor: str) -> None:
        with self._lock:
            rec = self.b.store.get(STATES)
            idx = rec.data.get("states") if rec else None
            idx = idx if isinstance(idx, dict) else {}
            now = time.time()
            for h in [h for h, v in idx.items() if now - v[0] > connect_seconds()]:
                self.b.store.delete("signin-state-" + h)
                idx.pop(h)
            mine = sorted((v[0], h) for h, v in idx.items() if v[1] == actor)
            while len(mine) >= MAX_STATES_PER_PERSON:
                _, h = mine.pop(0)
                self.b.store.delete("signin-state-" + h)
                idx.pop(h)
            idx[hashlib.sha256(state.encode()).hexdigest()] = [now, actor]
            self.b.store.put(STATES, {"states": idx})

    # -- finish ---------------------------------------------------------------------------------
    def owns(self, state) -> bool:
        return isinstance(state, str) and state.startswith(STATE_PREFIX) and len(state) <= 100 \
            and self.b.store.get(_state_path(state)) is not None

    def _trade(self, code: str, verifier: str):
        """The code -> Google's ID token, at Google's token address with the deployment's client, over the guarded
        token client. Only the ID token is taken from the answer; an access or refresh token in it is dropped and never kept."""
        client = self.client()
        form = {"client_id": client["client_id"], "client_secret": client["client_secret"], "grant_type": "authorization_code",
                "code": code, "code_verifier": verifier, "redirect_uri": self.redirect()}
        del client
        with token_client(self.token_transport) as t:
            try:
                r = t.post(TOKEN_URL, data=form)
            except (httpx.ConnectError, httpx.ConnectTimeout):
                raise Failed("provider_unreachable", 30) from None
            except httpx.HTTPError:
                raise Failed("provider_bad_answer", 30) from None
            finally:
                del form
        if r.status_code == 429 or r.status_code >= 500:
            raise Failed("provider_unavailable", 30)
        if r.status_code != 200:
            raise Refused("sign_in_refused")
        try:
            answer = r.json()
        except ValueError:
            raise Refused("sign_in_refused") from None     # the code is single-use: a retry cannot work
        return answer.get("id_token") if isinstance(answer, dict) else None

    def complete(self, who: dict, state: str, code: str, error: str) -> dict:
        rec = self.b.store.get(_state_path(state))
        self.b.store.delete(_state_path(state))                 # one use, whatever happens next
        data = rec.data if rec else {}
        _check_state(data, who, error, code)
        gid = data["gid"]
        with self._grant_lock(gid):                 # one sign-in for each Grant at a time (two tabs)
            body, conn = self._checked(gid, who["actor"])
            if self.keys.has(gid):
                raise Refused("grant_already_active")
            id_token = self._trade(code, data["verifier"])
            claims = claims_of(id_token)
            self._check_claims(claims)
            block = conn["sign_in"]
            check = block.get("signed_in")
            if check is not None and "call" not in check:
                self._same(field(claims, check["field"]), check["value"])
            if "key" not in block:
                raise Refused("sign_in_without_key")        # this image keeps a key from a call only
            got = declared_call.call(conn, block["key"]["call"], {KEY_ARG: id_token}, None, person=who["actor"])
            del id_token
            key, acct = _key_pair(got, block["key"])
            if check is not None and "call" in check:
                seen = declared_call.call(conn, check["call"], {}, key, person=who["actor"])
                self._same(field(seen, check["field"]), check["value"])
            self._keep(gid, body, conn, key, data["actor"])
            del key
        return self._connected(gid, conn["name"], data["actor"], acct)

    def with_key(self, gid: str, who: dict, key) -> dict:
        """The same end without a sign-in, where the Connection takes a key the person made at the service (`sign_in.own_key`). The service itself
        says whose it is, and each field of `refused` must be false in its answer: an administrator's key opens more than one's own account."""
        if who.get("role") != "human":
            raise Refused("person_only")
        if not isinstance(key, str) or not 8 <= len(key) <= 4096 or not (key.isascii() and key.isprintable()):
            raise Refused("key_refused")
        with self._grant_lock(gid):
            body, conn = self._checked(gid, who["actor"])
            own = conn["sign_in"].get("own_key")
            if own is None:
                raise Refused("no_own_key")
            if self.keys.has(gid):
                raise Refused("grant_already_active")
            try:
                whose = declared_call.call(conn, own["call"], {}, key, person=who["actor"])
            except Refused as e:
                raise Refused("key_refused" if e.reason in ("provider_refused", "provider_not_allowed") else e.reason) from None
            if any(field(whose, f) is not False for f in own.get("refused", ())):
                raise Refused("key_too_wide")
            acct = field(whose, own["account"])
            if isinstance(acct, bool) or not isinstance(acct, (str, int)) or acct == "":
                raise Failed("provider_bad_answer", 30)
            self._keep(gid, body, conn, key, who["actor"])
        return self._connected(gid, conn["name"], who["actor"], acct)

    def _keep(self, gid: str, body: dict, conn: dict, key: str, actor: str) -> None:
        _, states = self.grants.fetch(gid)
        if gr.ended(states):
            raise Refused("grant_inactive")
        if body.get("person") != actor:                    # the person of the signed call is the Grant's own
            raise Refused("grant_void")
        self.keys.keep(gid, conn["name"], key, actor)
        self._write_active(gid, "broker:" + conn["name"])

    def _connected(self, gid: str, name: str, actor: str, account) -> dict:
        """account: None where the Connection does not say which field of the answer it is; then nothing is told of it."""
        log_event("grant_key_kept", fields={"connection": name})
        if self.writer is not None and account is not None:
            self.connect_event(gid, name, {"event_type": "grant.connected", "person": actor, "grant": gid, "account": account})
        return {"status": "connected", "connection_id": gid}

    def _check_claims(self, claims: dict) -> None:
        aud = claims.get("aud")
        if self.client()["client_id"] not in (aud if isinstance(aud, list) else [aud]):
            raise Refused("sign_in_refused")
        if isinstance(claims.get("exp"), (int, float)) and claims["exp"] < time.time():
            raise Refused("sign_in_refused")

    def _write_active(self, gid: str, source: str) -> None:
        if self.writer is not None:
            try:
                self.writer.add_fact(gid, {"kind": "grant", "state": "active",
                                           "at": self.now().strftime("%Y-%m-%dT%H:%M:%SZ")}, source)
            except Exception:
                self.keys.end(gid, why="connect_write")     # nothing half-connected: no `active`, no key
                raise

    def connect_event(self, gid: str, name: str, ebody: dict) -> bool:
        """The broker's own connect event on the Connection's node; kept for the next pass when the core does not take it."""
        node = self.connections.node_of(name) if hasattr(self.connections, "node_of") else None
        fact = {"kind": "hook", "connection": name, "event_id": "connect:" + gid, "body": ebody}
        ok = False
        if node:
            try:
                self.writer.add_fact(node, fact, "broker:" + name, once=True)
                ok = True
            except Failed:
                ok = False
        with self._lock:
            rec = self.b.store.get(PENDING)
            pend = rec.data.get("pending") if rec else None
            pend = pend if isinstance(pend, dict) else {}
            if ok and pend.pop(gid, None) is not None:
                self.b.store.put(PENDING, {"pending": pend})
            elif not ok:
                pend[gid] = [name, ebody]
                self.b.store.put(PENDING, {"pending": pend})
        log_event("connect_event", fields={"connection": name, "written": ok})
        return ok

    def retry(self) -> None:
        rec = self.b.store.get(PENDING)
        for gid, (name, ebody) in list(((rec.data.get("pending") if rec else None) or {}).items()):
            self.connect_event(gid, name, ebody)

    @staticmethod
    def _same(got, want) -> None:
        if not isinstance(got, (str, int)) or not isinstance(want, (str, int)) or str(want) == "" \
                or str(got).strip().lower() != str(want).strip().lower():
            raise Refused("account_mismatch")
