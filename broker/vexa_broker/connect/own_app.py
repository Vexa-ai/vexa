"""connect/own_app.py · a service a person connects for themself with an OAuth app they registered.

Beside connect/own_key.py, on its store, index, limits, follower and one way out. The record is a Connection too, written by the
person's agent, naming a provider instead of a host and a key: {kind, provider, why}, with no client id,
secret or URL (the app is the person's own, given only at their yes). Everything that reaches the provider
comes from the image's reviewed own_oauth_providers.v1.json: the authorize, token and revoke endpoints, the scope ceiling, the one
API host and the declared calls (GET only). The person gives their app's client id and secret, nothing else.
A provider whose customers each have an address of their own (`org` in the list) is named with it: {kind, provider, why, org}. The list
says which addresses are the provider's, by how they end; any other is refused, and the page shows the one that is used.

  own-<record id>  {kind: oauth, owner, spec, hash, group, group_name, client: {client_id, client_secret, at},
                    tokens: {access_token, refresh_token, expires_at, scope, renewed_at, lives} | null, state: pending|connected|needs_reconnect, at,
                    generation: new with every other app or address, and with a start after an end}
  own-state-<sha256(state)>  {rid, actor, verifier, at, generation}   one use, connect_minutes, the person who started it, for the agreement they started it under

  POST /api/own/{rid}/view        an oauth record gains kind "oauth", the provider's endpoints and calls, and the kept client id
  POST /api/own/{rid}/connect     {client_id, client_secret, group, group_name, hash}: kept, answered {status: authorize, authorize_url}
  POST /api/own/callback          {state, code?, error?}, forwarded by the core as the person who started it: the exchange
  POST /api/own/{rid}/disconnect  the owner: revoked at the provider (best effort), then deleted
  POST /own                       a declared call, the token refreshed within 5 min of expiry, or once when the service refuses it; invalid_grant: needs reconnect

A provider that ends a sign-in nobody uses names `renew_every`: a thread of its own (renew_quiet) renews what is older, call or no call.

The client secret and the tokens are in no answer, log line or error.

One file, longer than most: the list of providers is read by the same words that then make each call, and the sign-in, the renewal and the end write one record under one lock.
"""
from __future__ import annotations

import base64
import copy
import hashlib
import json
import re
import secrets
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlsplit

import httpx

from ..calls import declared_call as dc
from . import own_key as ok
from ..connections.own_address import PLACE as ORG
from ..google import providers
from ..outside import address as ssrf
from ..connections.catalog import HOST
from ..door.signed import UUID
from ..outside.faults import UpstreamFault
from ..connections.grants import Failed, Refused
from ..connections.limits import connect_seconds, limit
from ..obs import log_event
from ..google.provider_base import ProviderError
from ..store.port import Record, StoreUnavailable

CALLBACK_PATH = "/api/auth/callback/own"
AGREED = ("generation", "client", "hash")  # what a person agreed to: a new app, address or sign-in after an end is another agreement
STATE_PREFIX = "vxo_"
STATES = "own-states"                      # {state hash: [at, actor]}: swept when it is over, at most 5 per person
MAX_STATES_PER_PERSON = 5               # sign-ins one person has begun and not finished. One more ends the oldest
REFRESH_BEFORE = 300                       # seconds before expiry a token is refreshed
REFUSED_AGAIN = 300                        # a token renewed less than this many seconds ago is not renewed for a refusal: it is no old one
QUIET_EVERY, QUIET_WAIT = 600, 3600        # seconds between two passes over the quiet sign-ins, and before one whose renewal failed is tried again
PUT_TRIES, PUT_PAUSE = 4, 0.2              # a store that does not answer is asked again: a renewed token that is not kept is lost for good
_CLIENT_ID = re.compile(r"[\x21-\x7e]{1,300}")
_SECRET = re.compile(r"[\x21-\x7e]{1,500}")
FILE = Path(__file__).parents[1] / "outside" / "own_oauth_providers.v1.json"

#: the fixed words of each refusal (the page shows them as they are)
WORDS = {
    "not_found": "This connection isn't there any more.",
    "bad_fields": "Something is missing. Open the link again.",
    "changed": "This changed after the page opened. Open the link again.",
    "unknown_provider": "Claude has to fix this first: this service can't be connected with your own app.",
    "client_id": "Paste your app's client ID.",
    "client_secret": "Paste your app's client secret.",
    "not_configured": "Connecting your own app isn't set up here yet.",
    "too_many_connections": "You have too many connections. Ask Claude to disconnect one.",
    "consent_state": "This sign-in has expired or was already used. Start again.",
    "consent_refused": "Access wasn't allowed, so nothing was connected.",
    "scope_wider": "Your app was granted more than reading. Nothing was kept.",
    "scope_missing": "Not every permission was allowed. Start again and allow it.",
    "exchange_failed": "The service didn't accept your app. Check the client ID and secret, then start again.",
    "needs_reconnect": "Open the connection and sign in again.",
    "not_connected": "Finish signing in first.",
}


def _https(u) -> bool:
    p: Any = urlsplit(u) if isinstance(u, str) else None
    return bool(p) and p.scheme == "https" and bool(p.hostname) and HOST.fullmatch(p.hostname or "") is not None \
        and p.port is None and not p.query and not p.fragment and not p.username and not p.password \
        and p.netloc == p.hostname and not ssrf.is_blocked_hostname(p.hostname)


def _arg_rule_ok(r) -> bool:
    if not isinstance(r, dict):
        return False
    if "enum" in r:
        return set(r) == {"enum"} and isinstance(r["enum"], list) and r["enum"] and all(isinstance(x, str) for x in r["enum"])  # type: ignore[return-value]  # [] or the list, read as a bool by callers
    if r.get("type") == "int":
        return set(r) <= {"type", "min", "max"} and all(isinstance(r.get(k, 0), int) for k in ("min", "max"))
    if r.get("type") == "string":
        if "pattern" in r:
            re.compile(r["pattern"])
        return set(r) <= {"type", "max", "pattern"} and isinstance(r.get("max", 1000), int)
    return False


ADDRESSES = ("authorize", "token", "revoke", "host")
OPTIONAL = {"client_auth", "org", "lifetime", "renew_every"}
# two names or more, and of two the first is four letters or longer: not .com, .co.uk or .com.au. A shared site such as .github.io fits and
# must not be listed: whoever reviews the list reads each ending. Three letters, as in .sap.com, do not fit: such a service needs a change here
_ORG_ENDS = re.compile(r"\.(?:[a-z0-9][a-z0-9-]{2,61}[a-z0-9]|[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?){1,4})\.[a-z]{2,63}")
_LABEL = re.compile(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?")


def _org_ok(rule: dict, org) -> bool:
    """one label, then exactly one of the endings the list gives this provider"""
    return isinstance(org, str) and any(org.endswith(e) and _LABEL.fullmatch(org[:-len(e)]) is not None for e in rule["ends"])


def _at(p: dict, org: str) -> dict:
    return {**p, **{k: p[k].replace(ORG, org) for k in ADDRESSES}}


def provider_of(spec: dict) -> Optional[dict]:
    """the provider a record names, its addresses filled with the record's own when it has one; None: not on the list, or not so"""
    p = PROVIDERS.get(spec["provider"]) if isinstance(spec.get("provider"), str) else None
    if p is None or ("org" in p) != ("org" in spec):
        return None
    if "org" not in p:
        return p
    return _at(p, spec["org"]) if _org_ok(p["org"], spec["org"]) else None


def _check_org(p: dict, bad) -> list:
    """the entry as it is for one customer at each of its endings, to be checked like any other"""
    if "org" not in p:
        return [p]
    ends = p["org"].get("ends") if isinstance(p["org"], dict) and set(p["org"]) == {"ends"} else None
    if not isinstance(ends, list) or not ends or not all(isinstance(e, str) and _ORG_ENDS.fullmatch(e) for e in ends):
        raise bad("org is {ends: [the endings of the provider's own addresses]}")
    if p["host"] != ORG or not all(isinstance(p[k], str) and p[k].startswith("https://" + ORG + "/") for k in ("authorize", "token", "revoke")):
        raise bad("with org every address is the customer's own")
    return [_at(p, "example" + e) for e in ends]


def _check_entry(name, p: dict) -> None:
    bad = lambda why, name=name: ValueError("own_oauth_providers.v1.json: %s: %s" % (name, why))  # noqa: E731
    if not {"title", "authorize", "token", "revoke", "scopes", "params", "host", "calls"} <= set(p) \
            <= {"title", "authorize", "token", "revoke", "scopes", "params", "host", "calls"} | OPTIONAL:
        raise bad("fields")
    p.setdefault("client_auth", "body")
    for one in _check_org(p, bad):
        _check_one(one, bad)


def _check_one(p: dict, bad) -> None:
    if not all(isinstance(p.get(k, 60), int) and p.get(k, 60) >= 60 for k in ("lifetime", "renew_every")):
        raise bad("lifetime and renew_every are seconds, at least 60")
    if p["client_auth"] not in ("body", "basic"):
        raise bad("client_auth is body or basic")
    if not all(_https(p[k]) for k in ("authorize", "token", "revoke")):
        raise bad("endpoints are https on a fixed host, no port or query")
    if not isinstance(p["host"], str) or not HOST.fullmatch(p["host"]) or ssrf.is_blocked_hostname(p["host"]):
        raise bad("host")
    if not isinstance(p["scopes"], list) or not p["scopes"] or not all(isinstance(s, str) and " " not in s for s in p["scopes"]):
        raise bad("scopes")
    if not isinstance(p["params"], dict) or set(p["params"]) & {"client_id", "redirect_uri", "response_type", "scope", "state",
                                                                "code_challenge", "code_challenge_method"}:
        raise bad("params")
    _check_calls(p, bad)


def _check_calls(p: dict, bad) -> None:
    for cn, c in (p["calls"] or {}).items():
        if not isinstance(c, dict) or c.get("method") != "GET" or set(c) != {"method", "path", "reads", "args"} \
                or not isinstance(c["args"], dict) or not all(_arg_rule_ok(r) for r in c["args"].values()) \
                or ok.call_fits(cn, {"path": c["path"], "args": list(c["args"]), "reads": c["reads"]}):
            raise bad("call " + str(cn))


def load(path=FILE) -> dict:
    """the reviewed providers, or ValueError: a file that is not own_oauth_providers.v1, an endpoint off https or carrying a query,
    a call that is not a GET or whose path or arguments could act (own_keys' own rules)"""
    return read(json.loads(Path(path).read_text(encoding="utf-8")))


def read(d) -> dict:
    """load for a document already read"""
    out = d.get("providers") if isinstance(d, dict) and d.get("contract") == "own_oauth_providers.v1" else None
    if not isinstance(out, dict) or not out:
        raise ValueError("own_oauth_providers.v1.json: not own_oauth_providers.v1")
    out = copy.deepcopy(out)                   # what is read stays as it was given: the image's own list is compared with a newer one
    for name, p in out.items():
        _check_entry(name, p)
    return out


PROVIDERS = load()


def providers_of(document: dict):
    """The providers of a newer list of the outside, checked; the call it answers puts them in place (outside/signed_list.py)."""
    providers = read(document)

    def place() -> None:
        global PROVIDERS
        PROVIDERS = providers
    return place


# ---- the record --------------------------------------------------------------------------------------------------------------
def spec_of(body) -> Optional[dict]:
    """the body of a Connection opened with a person's own app -> {provider, why} and its org when it has one, else None"""
    if not isinstance(body, dict) or body.get("kind") != ok.KIND or set(body) - {"org"} != {"kind", "provider", "why"}:
        return None
    return {k: v for k, v in body.items() if k != "kind"}


def fits(spec) -> str:
    if not isinstance(spec, dict) or provider_of(spec) is None:
        return "unknown_provider"
    if not ok.is_text(spec["why"], 160):
        return "unknown_provider"
    return ""


def _fields(body) -> tuple:
    if not isinstance(body, dict) or not ({"client_id", "client_secret", "group", "group_name", "hash"} <= set(body)
                                          <= {"client_id", "client_secret", "group", "group_name", "hash", "provider"}):
        raise Refused("bad_fields")
    cid, secret, group, gname, hx = (body[k] for k in ("client_id", "client_secret", "group", "group_name", "hash"))
    if not isinstance(hx, str) or not ok.HEX.fullmatch(hx) or (group is None) != (gname is None) or (
            group is not None and not (isinstance(group, str) and UUID.fullmatch(group) and isinstance(gname, str)
                                       and len(gname) <= 200)):
        raise Refused("bad_fields")
    cid = cid.strip() if isinstance(cid, str) else cid
    secret = secret.strip() if isinstance(secret, str) else secret
    if not isinstance(cid, str) or not _CLIENT_ID.fullmatch(cid):
        raise Refused("client_id")
    if not isinstance(secret, str) or (secret and not _SECRET.fullmatch(secret)):
        raise Refused("client_secret")
    return cid, secret, group, gname, hx


def _arg_ok(rule: dict, v) -> bool:
    if "enum" in rule:
        return isinstance(v, str) and v in rule["enum"]
    if rule["type"] == "int":
        return isinstance(v, int) and not isinstance(v, bool) and rule.get("min", v) <= v <= rule.get("max", v)
    return isinstance(v, str) and 0 < len(v) <= rule.get("max", 1000) and v.isprintable() \
        and ("pattern" not in rule or re.fullmatch(rule["pattern"], v) is not None)


def declared_url(p: dict, name, args):
    """(URL, query) of one declared call on the provider's one host; Refused for anything else"""
    c = p["calls"].get(name) if isinstance(name, str) else None
    if c is None:
        raise Refused("unknown_call")
    if not isinstance(args, dict) or set(args) - set(c["args"]):
        raise Refused("unknown_argument")
    if not all(_arg_ok(c["args"][k], v) for k, v in args.items()):
        raise Refused("bad_argument")
    used: set = set()
    path = dc.fill(c["path"], args, used)
    return dc.sent_url(p["host"], path), [(k, v) for k, v in args.items() if k not in used]


def _place(spec: dict) -> tuple:
    """where a sign-in goes: an app's secret and its tokens are used there and nowhere else"""
    return spec.get("provider"), spec.get("org")


def _margin(t: dict) -> float:
    """how long before its end a token is renewed: at half its life when it lives less than two REFRESH_BEFORE"""
    return min(REFRESH_BEFORE, float(t.get("lives", 2 * REFRESH_BEFORE)) / 2)


def _state_path(state: str) -> str:
    return "own-state-" + hashlib.sha256(state.encode()).hexdigest()


class OwnOAuth:
    """the OAuth kind of an OwnKeys: its store, index, follower and one way out are the OwnKeys' own"""

    def __init__(self, keys, *, redirect: Optional[str] = None):
        self.k, self._redirect = keys, redirect
        self._locks: dict[str, threading.Lock] = {}
        self._lock = threading.Lock()
        self._not_before: dict[str, float] = {}            # a quiet sign-in whose renewal failed -> when it is tried again
        self.revoke_inline = False                         # True: a revoke is done when the call returns (the suite)

    @property
    def b(self):
        return self.k.b

    def redirect(self) -> str:
        if self._redirect is not None:
            return self._redirect
        origin = getattr(self.b.settings, "public_origin", "")
        return origin + CALLBACK_PATH if origin else ""

    def _rid_lock(self, rid: str) -> threading.Lock:
        with self._lock:
            return self._locks.setdefault(rid, threading.Lock())

    # ---- the page ------------------------------------------------------------------------------------------------------
    def page(self, rid: str, owner: str, spec: dict) -> dict:
        p = provider_of(spec) if not fits(spec) else None
        if p is None:
            return {"status": "refused", "reason": "unknown_provider", "why": WORDS["unknown_provider"]}
        rec = self.b.store.get("own-" + rid)
        d = rec.data if rec else None
        client = {"client_id": d["client"]["client_id"], "at": d["client"]["at"]} \
            if d and d.get("kind") == "oauth" and d.get("owner") == owner and d.get("client") and _place(d["spec"]) == _place(spec) else None
        return {"status": "ok", "kind": "oauth", "id": rid, "title": p["title"], "why": spec["why"], "provider": spec["provider"],
                "authorize_base": p["authorize"], "redirect_uri": self.redirect() or None, "scopes": list(p["scopes"]),
                "host": p["host"], "warning": "",
                "calls": [{"path": c["path"], "args": list(c["args"]), "reads": c["reads"]} for c in p["calls"].values()],
                "hash": ok.digest(rid, spec), "replaces": self.k._replaces(rid, owner, p["host"]), "client": client,
                **({"kept": {"group": d["group"]}} if client else {})}

    # ---- connect: the app kept, the consent link answered ---------------------------------------------------------------
    def connect(self, rid: str, owner: str, body: dict, who: dict) -> dict:
        cid, secret, group, gname, seen = _fields(body)
        if not isinstance(rid, str) or not UUID.fullmatch(rid) or not self.k._one_more_try(rid):
            raise Refused("not_found")
        node, states = self.k.source.fetch(rid, strict=True)
        spec = spec_of((node or {}).get("body"))
        if node is None or node.get("by") != owner or spec is None or ok.ended_by(states, owner):
            raise Refused("not_found")
        if ok.digest(rid, spec) != seen:
            raise Refused("changed")
        p = provider_of(spec) if not fits(spec) else None
        if p is None or body.get("provider", spec["provider"]) != spec["provider"]:
            raise Refused("unknown_provider")
        redirect = self.redirect()
        if not redirect:
            raise Refused("not_configured")
        before = self.b.store.get("own-" + rid)
        generation = self._keep_app(rid, owner, spec, p, (cid, secret, group, gname, seen), who)
        d = before.data if before else {}
        if not secret and d.get("state") == "connected" and d["hash"] == seen and d["group"] != group:
            return {"status": "connected", "title": p["title"]}      # only who may use it is new: the service has nothing to ask
        state = STATE_PREFIX + secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(64)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        self._remember_state(state, owner)
        self.b.store.put(_state_path(state), {"rid": rid, "actor": owner, "verifier": verifier, "at": time.time(), "generation": generation})
        url = providers.authorize(p, {"client_id": cid}, redirect, state, challenge)
        return {"status": "authorize", "authorize_url": url, "title": p["title"]}

    def _keep_app(self, rid: str, owner: str, spec: dict, p: dict, fields: tuple, person: dict) -> Optional[str]:
        """the app kept under this record; answers the generation of the agreement"""
        cid, secret, group, gname, seen = fields
        with self.k._lock:
            rec = self.b.store.get("own-" + rid)
            d: Any = rec.data if rec and rec.data.get("kind") == "oauth" and rec.data.get("owner") == owner else None
            here = d is not None and _place(d["spec"]) == _place(spec)
            if not secret:                                     # a reconnect: the kept secret of the same app, at the same address
                if not here or (d.get("client") or {}).get("client_id") != cid:
                    raise Refused("client_secret")
                secret = d["client"]["client_secret"]
            ix = self.k._index()
            if rid not in ix["c"] and sum(o == owner for o, _, _ in ix["c"].values()) >= limit("connections_most"):
                raise Refused("too_many_connections")
            self.b.audit(person, rid, "own.oauth.connect", "client_kept")
            same = here and d["client"]["client_id"] == cid and d["client"]["client_secret"] == secret
            ix["c"][rid] = [owner, group, p["host"]]          # the index first: a kept secret is never left out of it
            self.b.store.put(ok.INDEX, ix)
            now = int(self.k.clock())
            as_it_was = {k: d.get(k) for k in ("client", "tokens", "state", "generation")} if same else {
                "client": {"client_id": cid, "client_secret": secret, "at": now}, "tokens": None, "state": "pending", "generation": uuid.uuid4().hex}
            self.b.store.put("own-" + rid, {"kind": "oauth", "owner": owner, "spec": spec, "hash": seen, "group": group, "group_name": gname,
                                            **as_it_was, "at": (d or {}).get("at", now)})
            if d is not None and not (here and d["client"]["client_id"] == cid):
                self.revoke(d, "app_changed")                 # at the address they were given for. Not for a new secret of the same app: the
        return as_it_was["generation"]                        # service may end with them what the person has through that app elsewhere

    def _remember_state(self, state: str, actor: str) -> None:
        with self._lock:
            rec = self.b.store.get(STATES)
            idx = dict((rec.data.get("states") if rec else None) or {})
            now = time.time()
            for h in [h for h, v in idx.items() if now - v[0] > connect_seconds()]:
                self.b.store.delete("own-state-" + h)
                idx.pop(h)
            mine = sorted((v[0], h) for h, v in idx.items() if v[1] == actor)
            while len(mine) >= MAX_STATES_PER_PERSON:
                _, h = mine.pop(0)
                self.b.store.delete("own-state-" + h)
                idx.pop(h)
            idx[hashlib.sha256(state.encode()).hexdigest()] = [now, actor]
            self.b.store.put(STATES, {"states": idx})

    # ---- the callback --------------------------------------------------------------------------------------------------
    def callback(self, body, who: dict) -> dict:
        data, code = self._spent_state(body, who)
        rid, owner = data["rid"], data["actor"]
        with self._rid_lock(rid):
            kept = self.b.store.get("own-" + rid)
            d = kept.data if kept else None
            if not d or d.get("kind") != "oauth" or d.get("owner") != owner:
                raise Refused("not_found")
            if data.get("generation") != d.get("generation"):
                raise Refused("changed")                              # begun before an end, another app or another address: its code goes nowhere
            self._as_agreed(rid, d)                                   # the record now: gone, revoked or changed, and nothing
            p = provider_of(d["spec"])
            if p is None:                                             # no longer on the list since the sign-in began
                raise Refused("unknown_provider")
            tokens = self._exchange(p, d, code, data["verifier"])
            if not self._write_kept(rid, owner, kept, p, tokens, who):       # ended, or its app given anew, while the service answered
                self.revoke_at_provider(p, [x for x in (tokens.get("refresh_token"), tokens["access_token"]) if x], "gone_meanwhile", self._client(d))
                raise Refused("changed")
        log_event("own_oauth_connected", fields={"provider": d["spec"]["provider"]})
        return {"status": "connected", "title": p["title"], "rid": rid, "group": d["group"]}

    def _spent_state(self, body, asker) -> tuple:
        if not isinstance(body, dict) or not ({"state"} <= set(body) <= {"state", "code", "error"}):
            raise Refused("bad_fields")
        state, code, error = body.get("state"), body.get("code"), body.get("error")
        if not isinstance(state, str) or not state.startswith(STATE_PREFIX) or len(state) > 100:
            raise Refused("consent_state")
        rec = self.b.store.get(_state_path(state))
        self.b.store.delete(_state_path(state))                # one use, whatever happens next
        data = rec.data if rec else {}
        if not data or time.time() - float(data.get("at", 0)) > connect_seconds() or data.get("actor") != asker.get("actor") \
                or asker.get("role") != "human":
            raise Refused("consent_state")
        if error or not isinstance(code, str) or not code or len(code) > 2048:
            raise Refused("consent_refused")
        return data, code

    def _exchange(self, p: dict, d: dict, code: str, verifier: str) -> dict:
        try:
            return providers.tokens(p, self._client(d), ceiling=p["scopes"], code=code, verifier=verifier,
                                    redirect=self.redirect(), basic=p["client_auth"] == "basic",
                                    widened=lambda ts: self.revoke_at_provider(p, ts, "scope_wider", self._client(d)))
        except ProviderError as e:
            raise Refused({"Granted permission is wider than allowed": "scope_wider",
                           "Required permission was not granted; reconnect this account": "scope_missing"}.get(
                               str(e), "exchange_failed")) from None
        except UpstreamFault:
            raise Failed("provider_unavailable", 30) from None

    def _write_kept(self, rid: str, owner: str, rec: Record, p: dict, got: dict, person: dict) -> bool:
        """the tokens of a sign-in kept, unless it was ended or its app given anew since `rec` was read: then nothing, False"""
        with self.k._lock:
            self.b.audit(person, rid, "own.oauth.callback", "connected")
            if not self._put_if_same(rid, rec, {"tokens": self._dated(got), "state": "connected"}, AGREED):
                self.b.audit(person, rid, "own.oauth.callback", "gone_meanwhile")
                return False
            ix = self.k._index()
            old = [r for r, (o, _, h) in ix["c"].items() if r != rid and o == owner and h == p["host"]]
            self.k._drop(ix, old)                                 # a new connection to the same host takes the old one's place
        return True

    def _dated(self, tokens: dict) -> dict:
        """what the service just gave, with when it did and how long the access token lives"""
        now, lives = self.k.clock(), tokens["expires_at"] - time.time()
        return {**tokens, "expires_at": now + lives, "renewed_at": now, "lives": lives}

    @staticmethod
    def _client(d: dict) -> dict:
        return {"client_id": d["client"]["client_id"], "client_secret": d["client"]["client_secret"]}

    # ---- use -----------------------------------------------------------------------------------------------------------
    def use(self, s: dict, d: dict) -> dict:
        p = provider_of(d["spec"])
        if p is None:
            raise Refused("unknown_provider")
        url, params = declared_url(p, s["call"], s["args"])     # an undeclared call or argument goes nowhere
        access = self._fresh(s["record"], p, d["hash"])
        code, _, answer = self.k._send({"key_in": "bearer", "headers": {}}, url, params, access, s["as"])
        if code == 401:                                         # ended before its time: renewed once, and the read asked once more
            newer = self._fresh(s["record"], p, d["hash"], refused=access)
            if newer != access:
                code, _, answer = self.k._send({"key_in": "bearer", "headers": {}}, url, params, newer, s["as"])
        if not 200 <= code < 300:
            return {"status": "refused", "reason": "the_service_said_no", "code": code}
        return {"status": "ok", "answer": answer}

    def renew_quiet(self) -> None:
        """one pass, in a thread of its own (start): a sign-in last renewed longer ago than its provider's `renew_every` is renewed, so
        that one nobody uses does not end. Its record is read first, as before every use: with no record, or no answer of the core,
        nothing is renewed. One whose renewal failed is tried again after QUIET_WAIT, and none that fails holds up the others"""
        kept = self.k._index()["c"]
        self._not_before = {rid: at for rid, at in self._not_before.items() if rid in kept}
        for rid in list(kept):
            if self.k.clock() < self._not_before.get(rid, 0):
                continue
            try:
                self._renew_when_due(rid)
            except (Refused, Failed):
                self._not_before[rid] = self.k.clock() + QUIET_WAIT
            except Exception as e:  # noqa: BLE001 — one that cannot be read or kept; said by kind only
                self._not_before[rid] = self.k.clock() + QUIET_WAIT
                log_event("own_renew_fault", level="warning", fields={"kind": type(e).__name__})

    def _renew_when_due(self, rid: str) -> None:
        rec = self.b.store.get("own-" + rid)
        d = rec.data if rec else {}
        p = provider_of(d["spec"]) if d.get("kind") == "oauth" and d.get("state") == "connected" and d.get("tokens") else None
        if p is None or "renew_every" not in p or self.k.clock() - float(d["tokens"].get("renewed_at", 0)) < p["renew_every"]:
            return
        try:
            self._as_agreed(rid, d)
        except (Refused, Failed):                             # nothing was asked of the service: looked at again in the next pass
            return
        self._fresh(rid, p, d["hash"], refused=d["tokens"]["access_token"])

    def start(self, every: int = QUIET_EVERY) -> threading.Thread:
        """the passes of renew_quiet, beside the thread that destroys ended keys: a service that is slow holds up none of that"""
        def loop():
            while True:
                try:
                    self.renew_quiet()
                except Exception:  # noqa: BLE001 — the next pass tries again
                    log_event("own_renew_fault", level="warning", fields={})
                time.sleep(every)
        t = threading.Thread(target=loop, name="own-quiet-renewal", daemon=True)
        t.start()
        return t

    def _as_agreed(self, rid: str, d: dict) -> None:
        """the record now, still the person's and still what they agreed to: else Refused, or Failed when the core does not answer"""
        node, states = self.k.source.fetch(rid, strict=True)
        spec = spec_of((node or {}).get("body"))
        if node is None or node.get("by") != d["owner"] or spec is None or ok.ended_by(states, d["owner"]):
            raise Refused("not_found")
        if ok.digest(rid, spec) != d["hash"]:
            raise Refused("changed")

    def _fresh(self, rid: str, p: dict, agreed: str, refused: Optional[str] = None) -> str:
        """the access token of what was agreed under this hash, whose provider is `p`. It is refreshed within _margin of its end, or when
        it is the one named as `refused`. Another caller may have renewed it meanwhile: a refresh token works once, so only one of them does
        it, under the lock; and one renewed less than REFUSED_AGAIN ago is answered as it is, for the service then refuses for another
        reason. When it cannot be renewed nothing is sent: _not_renewed"""
        with self._rid_lock(rid):
            rec = self.b.store.get("own-" + rid)
            if not rec:
                raise Refused("not_found")
            d = rec.data
            if d.get("hash") != agreed:                        # agreed anew meanwhile, perhaps for another address
                raise Refused("changed")
            if d.get("state") == "needs_reconnect":
                raise Refused("needs_reconnect")
            t = d.get("tokens")
            if d.get("state") != "connected" or not t:
                raise Refused("not_connected")
            if (t["access_token"] != refused or self.k.clock() - float(t.get("renewed_at", 0)) < REFUSED_AGAIN) \
                    and float(t.get("expires_at", 0)) - self.k.clock() > _margin(t):
                return t["access_token"]
            if not t.get("refresh_token"):
                self._mark(rid, rec, "needs_reconnect")
                raise Refused("needs_reconnect")
            try:
                new = providers.tokens(p, self._client(d), ceiling=p["scopes"], refresh=t["refresh_token"],
                                       basic=p["client_auth"] == "basic",
                                       widened=lambda ts: self.revoke_at_provider(p, ts, "scope_wider", self._client(d)))
            except ProviderError as e:
                raise self._not_renewed(rid, rec, e) from None
            except UpstreamFault:
                raise Failed("provider_unavailable", 30) from None
            new["scope"] = new.get("scope") or t.get("scope", "")
            new = self._dated(new)
            if not self._put_if_same(rid, rec, {"tokens": new}):
                self.revoke_at_provider(p, [x for x in (new.get("refresh_token"), new["access_token"]) if x], "gone_meanwhile", self._client(d))
                raise Refused("not_connected")
            return new["access_token"]

    def _not_renewed(self, rid: str, rec: Record, e: ProviderError):
        """what a refused renewal means. invalid_grant, or a grant wider or narrower than agreed: this sign-in is over, and it is kept so.
        Another error the service names, such as an app it does not know now: the person is told so, and the next use asks again. An answer
        that names none is no answer to this question: a sign-in is not ended for it"""
        error = getattr(e, "error", "invalid_grant")
        if error == "":
            return Failed("provider_unavailable", 30)
        if error == "invalid_grant":
            self._mark(rid, rec, "needs_reconnect")
        return Refused("needs_reconnect")

    def _put_if_same(self, rid: str, rec: Record, change: dict, same=AGREED + ("tokens", "state")) -> bool:
        """`change` kept, unless one of `same` is not as it was in `rec`: then nothing, False. Under the lock that every new app and every end
        takes, so none of them falls between the look and the write. A version alone would not do: a store counts from one again after a delete"""
        with self.k._lock:
            for left in reversed(range(PUT_TRIES)):
                try:
                    now = self.b.store.get("own-" + rid)
                    if now is not None and left < PUT_TRIES - 1 and all(now.data.get(k) == v for k, v in change.items()):
                        return True                            # an earlier try was kept, and only its answer was lost
                    if now is None or any(now.data.get(k) != rec.data.get(k) for k in same):
                        return False
                    self.b.store.put("own-" + rid, {**now.data, **change}, cas=now.version)
                    return True
                except StoreUnavailable:
                    if not left:
                        raise
                    time.sleep(PUT_PAUSE)
        return False

    def _mark(self, rid: str, rec: Record, state: str) -> None:
        d = rec.data
        if not self._put_if_same(rid, rec, {"state": state}):
            return
        self.b.audit({"actor": d["owner"], "session": "use", "role": "broker"}, rid, "own.oauth.state", state)

    # ---- revoke --------------------------------------------------------------------------------------------------------
    def revoke(self, d: dict, why: str) -> None:
        """at the provider's revoke endpoint, best effort: a failure is logged by its kind and the caller deletes anyway"""
        p = provider_of(d.get("spec") or {})
        t = d.get("tokens") or {}
        toks = [x for x in (t.get("refresh_token"), t.get("access_token")) if x]
        if p is not None and toks:
            # never under the caller's lock: _drop runs inside OwnKeys._lock, and a provider that does not answer
            # would stall every own-key yes, end and follower pass; the record is deleted at once, the revoke follows
            client = self._client(d) if d.get("client") else None
            if self.revoke_inline: self.revoke_at_provider(p, toks, why, client)
            else: threading.Thread(target=self.revoke_at_provider, args=(p, toks, why, client), name="own-oauth-revoke", daemon=True).start()

    @staticmethod
    def revoke_at_provider(p: dict, tokens, why: str, client: Optional[dict] = None) -> None:
        """`token` in the form; a client_auth basic provider also gets the app's id and secret as HTTP Basic"""
        if not tokens:
            return
        try:
            with httpx.Client(transport=dc.egress(), timeout=5, follow_redirects=False, trust_env=False) as http:
                for tok in tokens:
                    try:
                        http.post(p["revoke"], data={"token": tok},
                                  auth=(client["client_id"], client["client_secret"]) if client and p["client_auth"] == "basic" else None)
                    except Exception as e:  # noqa: BLE001 — best effort; said by kind only
                        log_event("own_oauth_revoke_failed", level="warning", fields={"kind": type(e).__name__, "why": why})
        except Exception as e:  # noqa: BLE001
            log_event("own_oauth_revoke_failed", level="warning", fields={"kind": type(e).__name__, "why": why})
