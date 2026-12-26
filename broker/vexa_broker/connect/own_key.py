"""connect/own_key.py · a service a person connects for themself, with that service's own key.

The proposal is a record in the brain (the Connections package's KeyConnection), written by the person's agent. Nothing of it is
here before the person's yes. At the yes the core gives this broker `see` on the record; the broker reads it itself, as its own
identity, refuses it unless it is exactly what the page showed (its hash), tries the key once and, only when that works, keeps

  own-<record id>  {owner, spec, hash, group, group_name, key, at}     in the encrypted store
  own-index        {"c": {record id: [owner, group, host]}}            no key

The host, headers and calls it will ever send to are this copy, never the record: an edit of the record moves nothing. Every use
reads the record again first: gone, revoked by its owner, or changed since the yes, and nothing is sent; a core that cannot be read
refuses the use too, and destroys nothing. A follower (every 60 s) destroys a key whose record the core positively answers is gone
(its owner erased, or it was erased) or carries a `grant` fact `revoked` its owner wrote: so a key outlives its owner's erase by
at most the follower's next pass after the core answers again, normally within two minutes, and is unusable from the erase on.
Apart from the pinned Connections (connections/catalog.py): other store names, other routes, its own limits; a pin is neither read nor
changed here, and a record is never a Connection.

  POST /api/own/{rid}/view      the record's owner (human, through the core's page): {body}: what the page shows and its hash
  POST /api/own/{rid}/connect   the record's owner (human): {key, group, group_name, hash}: the yes, tried once
  POST /own                     signed by the core for a person's agent: {v:1, own: "call", as, groups, record, call, args, ...}
  POST /api/own/callback        the person who started an OAuth consent: {state, code?, error?} (connect/own_app.py)
  POST /api/own/{rid}/disconnect the record's owner: revoked (an OAuth grant, at its provider) and deleted

An OAuthConnection record (a provider instead of a host and key) is connect/own_app.py's: its app's client id and secret, and its
tokens, kept under the same own-<record id>, its calls the image's own_oauth_providers.v1.json declares.

GET only; the key goes in one header. What reaches the service is checked here and in outside/address.py: https on the one host, every
address checked at each dial, no redirect, no proxy, a path or value that acts refused (ACTS) as declared and as filled. The key is
in no answer, log line or error: an answer of the service that holds it is refused whole.
"""
from __future__ import annotations

import base64
from types import GeneratorType
import fnmatch
import uuid
import hashlib
import json
import re
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.concurrency import run_in_threadpool

from ..calls import declared_call as dc, model as inference
from ..outside import internal_gateway, address as ssrf
from ..connections.catalog import _ARG, _BADHEADER, _CPATH, _DOTS, _HEADER, _HOST, _NAME, _NOCOOKIE, _NOTIFY, SENDS, fixed_headers_bad
from ..connections.grants import Failed, Refused
from ..obs import log_event
from ..store import StoreUnavailable

PATH = "/own"
KIND = "KeyConnection"
MAX_BODY = 64 * 1024
TRIES = 10                    # keys tried on one record in an hour
MAX_KEPT = 20                 # connections of one person
MAX_CALLS = 40
MAX_ANSWER = 256 * 1024
MAX_VALUE, MAX_URL = 1000, 4096
WAIT, TOTAL = 5.0, 20.0       # one read or dial; the whole call, name lookup included, after which the caller has its answer
PER_MINUTE, AT_ONCE, AT_ONCE_ALL = 30, 4, 8
INDEX = "own-index"
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_HEX = re.compile(r"[0-9a-f]{64}")
_KEY = re.compile(r"[\x21-\x7e]{8,4096}")
_PLACE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_.-]{0,63})\}")
#: a header a key may ride in: its name says key; never one that changes the request itself
_KEYHEADER = re.compile(r"(?i)authorization|.*(key|token|auth|secret).*")
_OVERRIDE = re.compile(r"(?i).*(override|forward|proxy).*")
#: argument names that would let a GET act: method overrides and verbs
NO_ARG = {"_method", "method", "x-http-method-override", "action", "_action", "op", "operation", "verb", "cmd", "command", "do"}
#: words that act, as a whole word in any case or spelling (delete, DELETE, bulkDelete, delete_all); STRONG ones also at a word's end
ACT_WORDS = {
    "send", "post", "create", "update", "upsert", "delete", "remove", "destroy", "insert", "write", "set", "add", "put", "patch",
    "edit", "revoke", "cancel", "archive", "unarchive", "publish", "unpublish", "invite", "join", "leave", "kick", "ban", "approve",
    "reject", "pay", "charge", "refund", "transfer", "execute", "exec", "run", "trigger", "start", "stop", "restart", "reset",
    "rotate", "enable", "disable", "logout", "signout", "unsubscribe", "subscribe", "upload", "rename", "close", "reopen",
    "schedule", "reschedule", "move", "merge", "submit", "assign", "unassign", "mute", "unmute", "lock", "unlock", "pin", "unpin",
    "star", "unstar", "follow", "unfollow", "purge", "wipe", "drop", "clear", "restore", "apply", "confirm", "accept", "decline",
    "mark", "sign", "import", "sync", "deploy", "kill", "terminate", "suspend", "resume", "grant", "share", "unshare", "mutate",
}
STRONG = {"delete", "remove", "destroy", "update", "create", "send", "write", "upload", "publish", "cancel", "revoke", "merge",
          "submit", "transfer", "refund", "charge", "execute", "trigger", "insert", "upsert", "archive", "purge", "rename", "mutate"}
_TOKEN = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|[0-9]+")
#: names that only mean this deployment or its network, or nothing public
_INSIDE = re.compile(r"(^|\.)(local|internal|localhost|svc|cluster|lan|home|corp|intranet|arpa|onion|test|invalid|example)$|(^|\.)xn--")
_HOST_RULES = {"scopes_header", "scopes_call", "scopes_at", "read_scopes", "make", "refuse_prefix"}


def _said(v) -> bool:
    return isinstance(v, str) and bool(v)


def _host_ok(k) -> bool:
    if not isinstance(k, dict) or not set(k) <= _HOST_RULES:
        return False
    scopes, prefixes = k.get("read_scopes", []), k.get("refuse_prefix", {})
    return isinstance(scopes, list) and all(_said(s) for s in scopes) \
        and isinstance(prefixes, dict) and all(_said(a) and _said(b) for a, b in prefixes.items()) \
        and all(_said(k[n]) for n in _HOST_RULES - {"read_scopes", "refuse_prefix"} if n in k)


def keys_of(document: dict):
    """What is known of services' own keys (outside/own_keys.json, or a newer list of the outside), checked: ValueError when it does
    not fit. The call it answers puts it in place (outside/signed_list.py)."""
    fields = {"names": dict, "key_shapes": dict, "refuse_domains": list, "hosts": dict}
    if document.get("contract") != "own_keys.v2" or not all(isinstance(document.get(n), t) for n, t in fields.items()):
        raise ValueError("own_keys.json: not own_keys.v2")
    names, shapes, domains, hosts = (document[n] for n in fields)
    if not all(_said(h) and _said(n) for h, n in names.items()) or not domains or not all(_said(x) for x in domains) \
            or not all(_said(s) and isinstance(to, list) and all(_said(h) for h in to) for s, to in shapes.items()) \
            or not all(_said(h) and _host_ok(k) for h, k in hosts.items()):
        raise ValueError("own_keys.json: bad entry")

    def place() -> None:
        global NAMES, SHAPES, KNOWN, REFUSE_DOMAINS
        NAMES, SHAPES, KNOWN, REFUSE_DOMAINS = names, shapes, hosts, tuple(domains)
    return place


NAMES: dict = {}
SHAPES: dict = {}
KNOWN: dict = {}
REFUSE_DOMAINS: tuple = ()
keys_of(json.loads((Path(__file__).parents[1] / "outside" / "own_keys.json").read_text(encoding="utf-8")))()


def _text(v, most: int) -> bool:
    """plain words for the page: one line, printable, no angle brackets"""
    return isinstance(v, str) and bool(v.strip()) and len(v) <= most and v.isprintable() and not set(v) & set("<>")


def _acts(text: str) -> bool:
    """the path, name or value says it changes something: any case, camelCase, any separator, once decoded too"""
    for s in {text, dc._decoded(text)}:
        if SENDS.search(s):
            return True
        if any(t.lower() in ACT_WORDS for t in _TOKEN.findall(s)):
            return True
        if any(len(c) > len(w) and c.endswith(w) for c in re.split(r"[^a-z]+", s.lower()) for w in STRONG):
            return True
    return False


def _under(host: str, domains) -> bool:
    return any(host == d or host.endswith("." + d) for d in domains if d)


# ---- the record, as its owner's agent wrote it ----------------------------------------------------------------------------
def spec_of(body) -> Optional[dict]:
    """a KeyConnection's body -> the spec this broker reads, or None when it is not one. key_in is bearer, token, basic or the name
    of the service's own key header; args and headers may be left out."""
    if not isinstance(body, dict) or body.get("kind") != KIND:
        return None
    need, may = {"service", "host", "why", "key_hint", "key_in", "calls", "check"}, {"headers"}
    if set(body) - {"kind"} - need - may or need - set(body):
        return None
    ki, calls, check = body["key_in"], body["calls"], body["check"]
    if not isinstance(ki, str) or not isinstance(calls, dict) or not isinstance(check, dict):
        return None
    plain = ki.lower() in ("bearer", "token", "basic")
    return {"service": body["service"], "host": body["host"], "why": body["why"], "key_hint": body["key_hint"],
            "key_in": ki.lower() if plain else "header", "header": None if plain else ki,
            "headers": body.get("headers") if body.get("headers") is not None else {},
            "calls": {n: {"path": c.get("path"), "args": c.get("args", []), "reads": c.get("reads")} if isinstance(c, dict) else c
                      for n, c in calls.items()},
            "try": {"call": check.get("call"), "args": check.get("args", {})}}


def digest(rid: str, spec: dict) -> str:
    """what the page showed, as the yes is bound to it: the record's id and its spec"""
    return hashlib.sha256(json.dumps({"record": rid, "spec": spec}, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=True).encode()).hexdigest()


def _host_bad(h, own_hosts) -> bool:
    return bool(not isinstance(h, str) or len(h) > 253 or not _HOST.fullmatch(h) or _INSIDE.search(h)
                or ssrf.literal_address(h) is not None or ssrf.is_blocked_hostname(h) or _under(h, tuple(own_hosts) + REFUSE_DOMAINS))


def _header_bad(hd) -> bool:
    return bool(not isinstance(hd, str) or not _HEADER.fullmatch(hd) or _BADHEADER.fullmatch(hd) or _NOCOOKIE.search(hd)
                or _OVERRIDE.fullmatch(hd) or not _KEYHEADER.fullmatch(hd))


def _versions_bad(vh, hd) -> bool:
    return fixed_headers_bad(vh, hd)      # the one check a declared service Connection's headers follow too


def _fields_bad(key, group, gname, hx) -> bool:
    return not isinstance(key, str) or not isinstance(hx, str) or not _HEX.fullmatch(hx) or (group is None) != (gname is None) or (
        group is not None and not (isinstance(group, str) and _UUID.fullmatch(group) and isinstance(gname, str) and len(gname) <= 200))


def fits(s, own_hosts=(), gateway=None) -> str:
    """'' when s is a spec this broker would run, else what is wrong, in words the agent can act on. gateway: the one name inside
    this deployment a host may be (internal_gateway.py), None for none"""
    if not isinstance(s, dict):
        return "this is not a service to connect"
    if not _text(s["service"], 40):
        return "service: its name, at most 40 characters"
    if not (gateway and s["host"] == gateway.host) and _host_bad(s["host"], own_hosts):
        return "host: one public name such as api.example.org: lower case, no https://, no port, no path"
    if not _text(s["why"], 160) or not _text(s["key_hint"], 240):
        return "why (at most 160 characters) and key_hint (at most 240) are one plain line each"
    hd = s["header"]
    if hd is not None and _header_bad(hd):
        return "key_in: bearer, token, basic, or the service's own key header, such as X-API-Key"
    vh = s["headers"]
    if _versions_bad(vh, hd):
        return "headers: at most two, each a version, such as {\"cal-api-version\": \"2026-05-01\"}"
    calls = s["calls"]
    if not isinstance(calls, dict) or not 1 <= len(calls) <= MAX_CALLS:
        return "calls: 1 to %d of them" % MAX_CALLS
    for n, c in calls.items():
        why = _call_fits(n, c)
        if why:
            return why
    t = s["try"]
    if not isinstance(t.get("call"), str) or t["call"] not in calls:
        return "check names one of the calls, and its args, to try the key with"
    try:
        _url(s, t["call"], t["args"])
    except Refused:
        return "check: args are that call's own, with a value for each {place}, and none that changes something"
    return ""


def _path_bad(p: str, bare: str) -> bool:
    return not _CPATH.fullmatch(bare.replace("@", "x")) or "{" in bare or "}" in bare or bool(_DOTS.search(p)) or "//" in p


def _arg_list_bad(a) -> bool:
    return not isinstance(a, list) or len(a) > 32 or len(set(a)) != len(a) or not all(
        isinstance(x, str) and _ARG.fullmatch(x) and not _NOCOOKIE.search(x) and not _NOTIFY.fullmatch(x)
        and x.lower() not in NO_ARG and not _acts(x) for x in a)


def _call_fits(n, c) -> str:
    if not isinstance(n, str) or not _NAME.fullmatch(n):
        return "a call's name is lower case, such as charts.list"
    if not isinstance(c, dict):
        return "call %s needs path and reads" % n
    p, a = c["path"], c["args"]
    if not isinstance(p, str):
        return "call %s: its path starts with / and has no ? or #" % n
    bare = _PLACE.sub("x", p)
    if _path_bad(p, bare):
        return "call %s: its path starts with / and has no ? or #" % n
    first = p.split("/")[1] if p.count("/") >= 1 else ""
    if not first or "{" in first:
        return "call %s: its path starts with a fixed part, such as /v1/, never a {place}" % n
    if _acts(bare) or _acts(n):
        return "call %s: only reading for now, and this looks like it changes something" % n
    if _arg_list_bad(a):
        return "call %s: args is a list of names, none of them a method or an action" % n
    if set(_PLACE.findall(p)) - set(a):
        return "call %s: each {place} of its path is one of its args" % n
    if not _text(c["reads"], 80):
        return "call %s: reads is what it reads, such as «your saved charts»" % n
    return ""


def _args_ok(a) -> bool:
    one = (str, int, float, bool)
    return isinstance(a, dict) and len(a) <= 32 and all(
        isinstance(k, str) and (isinstance(v, one) or (isinstance(v, list) and len(v) <= 64 and all(isinstance(x, one) for x in v)))
        and all(len(str(x)) <= MAX_VALUE for x in (v if isinstance(v, list) else [v]))
        for k, v in a.items())


def _url(spec: dict, name, args):
    """(the URL, its query) of one call; Refused when an argument moves it off the path that was said yes to, or acts"""
    c = spec["calls"].get(name) if isinstance(name, str) else None
    if c is None:
        raise Refused("unknown_call")
    if not _args_ok(args) or set(args) - set(c["args"]):
        raise Refused("unknown_argument")
    used: set = set()
    path = dc.fill(c["path"], args, used)
    if _acts(path):
        raise Refused("only_reads")
    params = [(k, str(x).lower() if isinstance(x, bool) else x) for k, v in args.items() if k not in used
              for x in (v if isinstance(v, list) else [v])]
    if any(isinstance(x, str) and x.strip().lower() in ACT_WORDS for _, x in params):   # only a value that is one act word whole:
        raise Refused("only_reads")                       # words inside a search (q=bulkDelete) go, as a GET's query
    url = dc.sent_url(spec["host"], path)
    if len(str(httpx.URL(url, params=params or None))) > MAX_URL:
        raise Refused("too_long")
    return url, params


# ---- what the page shows --------------------------------------------------------------------------------------------------
def title(spec: dict) -> str:
    """a name only for an exact host on the reviewed list; any other host is its own title"""
    return NAMES.get(spec["host"], spec["host"])


def warning(spec: dict) -> str:
    """the agent's words name a listed service, and this host is not that service's own"""
    said = re.sub(r"[^a-z0-9]", "", spec["service"].lower())
    for name in set(NAMES.values()):
        if said and re.sub(r"[^a-z0-9]", "", name.lower()) in said and NAMES.get(spec["host"]) != name:
            return "This is not %s's own address." % name
    return ""


def key_place(spec: dict) -> str:
    return {"bearer": "Authorization: Bearer", "token": "Authorization: Token", "basic": "Authorization: Basic"}.get(
        spec["key_in"], spec["header"] or "")


def view(rid: str, spec: dict, replaces: Optional[dict] = None, gateway=None) -> dict:
    """address: where the calls really go, which for the internal gateway (internal_gateway.py) is the setting's scheme and port"""
    k = KNOWN.get(spec["host"]) or {}
    inside = gateway is not None and spec["host"] == gateway.host
    return {"id": rid, "title": title(spec), "host": spec["host"], "address": gateway.address if inside else "https://" + spec["host"],
            "warning": warning(spec), "why": spec["why"],
            "key_hint": spec["key_hint"], "key_in": key_place(spec), "headers": dict(spec["headers"]),
            "calls": [{"path": c["path"], "args": list(c["args"]), "reads": c["reads"].strip()} for c in spec["calls"].values()],
            "checked": bool(set(k) & {"scopes_header", "scopes_call"}), "replaces": replaces, "hash": digest(rid, spec)}


def _headers(spec: dict, key: str) -> dict:
    how = spec["key_in"]
    h = {"Accept": "application/json", "Accept-Encoding": "identity", "User-Agent": "Vexa", **spec["headers"]}
    if how == "bearer":
        h["Authorization"] = "Bearer " + key
    elif how == "token":
        h["Authorization"] = "Token " + key
    elif how == "basic":
        h["Authorization"] = "Basic " + base64.b64encode((key if ":" in key else key + ":").encode()).decode()
    else:
        h[spec["header"]] = key
    return h


def _holds(key: str, raw: bytes, answer: Any, *, partial=False) -> bool:
    """the service's answer carries the key: as it is, in base64, or escaped (percent or JSON)"""
    forms = {key, quote(key, safe="")} | {base64.b64encode(x.encode()).decode().rstrip("=") for x in (key, key + ":")}
    if partial and any(answer.endswith(f[:i]) for f in forms for i in range(1, min(len(f), len(answer)+1))):
        return True
    text = raw.decode("utf-8", "replace")
    plain = json.dumps(answer, ensure_ascii=False)
    return any(f in text or json.dumps(f)[1:-1] in plain for f in forms)


def wrong_host(spec: dict, key: str) -> str:
    """a key whose shape says whose it is, sent anywhere else: refused before it leaves"""
    shapes = SHAPES
    for start in sorted(shapes, key=len, reverse=True):
        if key.startswith(start):
            hosts = shapes[start]
            if spec["host"] in hosts:
                return ""
            if not hosts:
                return "This looks like a cloud account's key. We won't send it to any service."
            return "This key is for %s. It only goes there." % hosts[0]
    return ""


def _ended(states, owner: str) -> bool:
    return any(isinstance(s, dict) and s.get("by") == owner and isinstance(s.get("body"), dict)
               and s["body"].get("state") == "revoked" for s in states or [])


class OwnKeys:
    def __init__(self, broker, source, *, own_hosts=(), clock=time.time) -> None:
        self.b, self.source, self.own_hosts, self.clock = broker, source, tuple(own_hosts), clock
        self.gateway = broker.settings.internal_gateway
        self._lock = threading.RLock()                  # the index: one broker process writes it
        self._busy: dict[str, int] = {}
        self._hits: dict[str, deque] = {}
        self._listener_status: dict = {}
        self._tries: dict[str, list] = {}
        from .own_app import OwnOAuth  # noqa: PLC0415 — the OAuth kind, on this store, index and way out
        self.oauth = OwnOAuth(self)

    # ---- the store -----------------------------------------------------------------------------------------------------
    def _index(self) -> dict:
        rec = self.b.store.get(INDEX)
        return {"c": dict((rec.data if rec else {}).get("c") or {})}

    def _kept(self, rid, person: str, groups) -> dict:
        rec = self.b.store.get("own-" + rid) if isinstance(rid, str) and _UUID.fullmatch(rid) else None
        d = rec.data if rec else None
        if d is None or not (d["owner"] == person or (d["group"] and d["group"] in groups)):
            raise Refused("not_found")
        return d

    def _drop(self, ix: dict, rids) -> None:
        for r in rids:
            rec = self.b.store.get("own-" + r)
            if rec is not None and rec.data.get("kind") == "oauth":
                self.oauth.revoke(rec.data, "ended")             # at the provider, best effort: a failure still deletes
            self.b.store.delete("own-" + r)                      # the key first: its index entry goes only once it is gone
            ix["c"].pop(r, None)
        self.b.store.put(INDEX, ix)

    # ---- limits --------------------------------------------------------------------------------------------------------
    def _take(self, person: str):
        with self._lock:
            now = time.monotonic()
            if len(self._hits) > 10000:
                self._hits = {k: v for k, v in self._hits.items() if v and now - v[-1] < 60}
            q = self._hits.setdefault(person, deque())
            while q and now - q[0] >= 60:
                q.popleft()
            if len(q) >= PER_MINUTE:
                raise Failed("too_many", int(60 - (now - q[0])) + 1)
            if self._busy.get(person, 0) >= AT_ONCE or sum(self._busy.values()) >= AT_ONCE_ALL:
                raise Failed("too_many", 5)
            q.append(now)
            self._busy[person] = self._busy.get(person, 0) + 1

    def _free(self, person: str):
        with self._lock:
            n = self._busy[person] - 1
            if n:
                self._busy[person] = n
            else:
                self._busy.pop(person)

    def _one_more_try(self, rid: str) -> bool:
        with self._lock:
            now = self.clock()
            if len(self._tries) > 10000:
                self._tries = {k: v for k, v in self._tries.items() if v[1] > now}
            n, until = self._tries.get(rid) or [0, now + 3600]
            if until <= now:
                n, until = 0, now + 3600
            if n >= TRIES:
                return False
            self._tries[rid] = [n + 1, until]
            return True

    # ---- the one way out -----------------------------------------------------------------------------------------------
    def _send(self, spec: dict, url: str, params, key: str, person: str):
        """-> (status, headers, the JSON answer or None). Never a key, a body or an address in what it raises."""
        self._take(person)
        try:
            code, headers, raw = self._fetch(url, params, _headers(spec, key))
        finally:
            self._free(person)
        if not 200 <= code < 300:
            return code, headers, None
        try:
            answer = json.loads(raw) if raw else {}
        except (ValueError, RecursionError):
            raise Refused("not_json") from None
        if _holds(key, raw, answer):
            raise Refused("answer_holds_the_key")
        return code, headers, answer

    def _fetch(self, url: str, params, headers: dict):
        """the call in a thread of its own, so the caller has its answer by TOTAL whatever the far side or the name lookup does;
        the thread itself ends by its own reads' WAIT"""
        box: dict = {}
        done = threading.Event()

        def run():
            try:
                box["r"] = self._fetch_now(url, params, headers)
            except BaseException as e:                      # noqa: BLE001 — handed to the caller as it is
                box["e"] = e
            finally:
                done.set()
        threading.Thread(target=run, name="own-call", daemon=True).start()
        if not done.wait(TOTAL):
            raise Failed("no_answer", 30)
        if "e" in box:
            raise box["e"]
        return box["r"]

    def _egress(self, url: str):
        """the internal gateway's transport for its exact host, the public one for any other"""
        if self.gateway and httpx.URL(url).host == self.gateway.host:
            return internal_gateway.transport(self.gateway, dc.TRANSPORT, dc.RESOLVER)
        return dc.egress()

    def _fetch_now(self, url: str, params, headers: dict):
        raw = bytearray()
        until = time.monotonic() + TOTAL
        try:
            with httpx.Client(transport=self._egress(url), timeout=httpx.Timeout(WAIT), follow_redirects=False, trust_env=False) as http:
                with http.stream("GET", url, params=params or None, headers=headers) as r:
                    if 200 <= r.status_code < 300:
                        if r.headers.get("content-encoding", "identity").lower() != "identity":
                            raise Refused("bad_answer")
                        for chunk in r.iter_bytes():
                            raw += chunk
                            if len(raw) > MAX_ANSWER:
                                raise Refused("answer_too_large")
                            if time.monotonic() > until:
                                raise Failed("no_answer", 30)
                    return r.status_code, r.headers, bytes(raw)
        except (Refused, Failed):
            raise
        except ssrf.SSRFError:
            raise Refused("not_reachable") from None
        except Exception as e:                          # noqa: BLE001 — the client's own, said by its kind only
            log_event("own_call_failed", level="warning", fields={"kind": type(e).__name__})
            raise Failed("no_answer", 30) from None

    def _too_much(self, spec: dict, key: str, headers, person: str):
        """(why the key may do too much or '', whether the service said what it may do)"""
        k = KNOWN.get(spec["host"]) or {}
        scopes = None
        if k.get("scopes_header") and k["scopes_header"] in headers:
            scopes = [x.strip() for x in headers[k["scopes_header"]].split(",") if x.strip()]
        elif k.get("scopes_call"):
            try:
                code, _, a = self._send(spec, dc.sent_url(spec["host"], k["scopes_call"]), None, key, person)
            except (Refused, Failed):
                code, a = 0, None
            if code == 200:                             # it answered: no list of scopes is a key without limits
                got = a.get(k["scopes_at"]) if isinstance(a, dict) else None
                scopes = got if isinstance(got, list) else ["*"]
        if scopes is None:
            return "", False
        wide = [x for x in scopes if not any(fnmatch.fnmatchcase(str(x), p) for p in k["read_scopes"])]
        return ("This key can change things. " + k["make"] if wide else ""), True

    # ---- the person's page ---------------------------------------------------------------------------------------------
    def _replaces(self, rid: str, owner: str, host: str) -> Optional[dict]:
        for r, (o, _, h) in self._index()["c"].items():
            if r != rid and o == owner and h == host:
                rec = self.b.store.get("own-" + r)
                return {"group_name": rec.data["group_name"] if rec else None}
        return None

    def page(self, rid: str, owner: str, body) -> dict:
        """what the page shows of a record its owner's core read for them; nothing is kept"""
        b = body.get("body") if isinstance(body, dict) and set(body) == {"body"} else None
        if isinstance(b, dict) and b.get("kind") == "OAuthConnection" and isinstance(rid, str) and _UUID.fullmatch(rid):
            from .own_app import spec_of as oauth_spec  # noqa: PLC0415
            o = oauth_spec(b)
            if o is None:
                raise Refused("not_found")
            return self.oauth.page(rid, owner, o)
        spec = spec_of(b) if isinstance(rid, str) and _UUID.fullmatch(rid) else None
        if spec is None:
            raise Refused("not_found")
        why = fits(spec, self.own_hosts, self.gateway)
        if why:
            return {"status": "no", "why": why}
        result = {"status": "ok", "kind": "key", **view(rid, spec, self._replaces(rid, owner, spec["host"]), self.gateway)}
        if inference.supported(spec):
            result["consent"] = inference.CONSENT
            with self._lock:
                rec = self._personal(rid, owner, result["hash"])
                if rec:
                    d = rec.data
                    result["saved"] = {"version": self._revision(rec), "purpose": d.get("purpose"),
                                       "limits": inference.limits(d["budget"]) if d.get("budget") else {}}
                    if d.get("budget") and "chat_tools" in inference.PURPOSES.get(d.get("purpose"), ()):
                        result["saved"]["consent_revision"] = self._consent_revision(rid, rec)
                    last = self._listener_status.get((owner, rid))
                    if last and last[0] == self._revision(rec) and self.clock() - last[1] < 3600:
                        result["saved"]["listener"] = inference.LISTENER_CODES[last[2]]
        return result

    @staticmethod
    def _revision(rec):
        # A delete and reconnect can reset the store version to one.
        return "%s.%d" % (rec.data.get("generation", "legacy"), rec.version)

    def _consent_revision(self, rid, rec):
        # Public change marker, never authorization. Include the generation across delete/reconnect.
        version = rid + ":" + self._revision(rec)
        return 1 + int(hashlib.sha256(version.encode()).hexdigest()[:13], 16)

    def _check_tool_consent(self, s, d):
        args = s["args"]
        if not isinstance(args, dict) or type(args.get("consent_revision")) is not int:
            raise Refused("inference_disabled")
        with self._lock:
            rec = self._personal(s["record"], s["as"], d["hash"])
            if not rec or rec.data != d:
                raise Refused("changed")
            uses = inference.PURPOSES.get(d.get("purpose"), ())
            if not d.get("budget") or "chat" not in uses or "chat_tools" not in uses:
                raise Refused("inference_disabled")
            if args["consent_revision"] != self._consent_revision(s["record"], rec):
                raise Refused("changed")
            since = d.get("starts", {}).get("chat_tools", d["at"])
            if type(args.get("created")) is not int or not since < args["created"] <= int(self.clock()):
                raise Refused("old_job")

    def _tool_stream(self, s, d, events):
        # StreamingResponse starts the iterator later. Recheck before its first provider request.
        try:
            self._check_tool_consent(s, d)
            yield from events
        except (Refused, StoreUnavailable) as exc:
            reason = exc.reason if isinstance(exc, Refused) else "unavailable"
            yield json.dumps({"status": "failed", "reason": reason}).encode() + b"\n"
        finally:
            events.close()

    def _personal(self, rid, owner, seen):
        rec = self.b.store.get("own-" + rid)
        if rec:
            d = rec.data
            if (d.get("owner") == owner and d.get("group") is None and d.get("key")
                    and d.get("hash") == seen and digest(rid, d["spec"]) == seen
                    and inference.supported(d["spec"])):
                return rec
        return None

    def _settings(self, rid, owner, body, who):
        if (not isinstance(rid, str) or not _UUID.fullmatch(rid)
                or set(body) != {"settings_version", "hash", "purpose", "limits"}
                or not isinstance(body["settings_version"], str) or who["actor"] != owner):
            raise Refused("bad_fields")
        purpose = body["purpose"]
        if (purpose is not None and (not isinstance(purpose, str) or purpose not in inference.PURPOSES)) or (purpose is None and body["limits"] is not None):
            raise Refused("bad_budget")
        budget = inference.limits(body["limits"]) if purpose else None
        node, states = self.source.fetch(rid, strict=True)
        spec = spec_of((node or {}).get("body"))
        if (not node or node.get("by") != owner or _ended(states, owner) or not spec
                or fits(spec, self.own_hosts, self.gateway) or not inference.supported(spec) or digest(rid, spec) != body["hash"]):
            raise Refused("changed")
        with self._lock:
            rec = self._personal(rid, owner, body["hash"])
            if not rec or self._revision(rec) != body["settings_version"]:
                raise Refused("changed")
            d = dict(rec.data)
            starts = {}
            now = int(self.clock())
            for use in ("web", "live_notes", "chat", "chat_tools"):
                if use in inference.PURPOSES.get(purpose, ()):
                    already = d.get("budget") and use in inference.PURPOSES.get(d.get("purpose"), ())
                    starts[use] = d.get("starts", {}).get(use, d["at"]) if already else now
            # Older workers consult only at. Rollback must never grant a
            # newly enabled use to a job created before its consent.
            d.update(budget=budget, purpose=purpose, starts=starts,
                     at=max([d["at"], *starts.values()]))
            self.b.audit(who, rid, "own.settings", "requested")
            self.b.store.put("own-" + rid, d, cas=rec.version)
        return {"status": "updated"}

    def connect(self, rid: str, owner: str, body, who: dict) -> dict:
        if isinstance(body, dict) and "settings_version" in body:
            return self._settings(rid, owner, body, who)
        if isinstance(body, dict) and "client_id" in body:
            return self.oauth.connect(rid, owner, body, who)     # an OAuth app: kept, and the consent link answered
        budget, purpose = None, None
        if isinstance(body, dict) and "limits" in body:
            body = dict(body)
            budget = inference.limits(body.pop("limits"))
            purpose = body.pop("purpose", "live_notes")
            if not isinstance(purpose, str) or purpose not in inference.PURPOSES:
                raise Refused("bad_budget")
        if not isinstance(body, dict) or set(body) != {"key", "group", "group_name", "hash"}:
            raise Refused("bad_fields")
        key, group, gname, seen = body["key"], body["group"], body["group_name"], body["hash"]
        if _fields_bad(key, group, gname, body["hash"]):
            raise Refused("bad_fields")
        if not isinstance(rid, str) or not _UUID.fullmatch(rid) or not self._one_more_try(rid):
            raise Refused("not_found")
        node, states = self.source.fetch(rid, strict=True)   # as this broker: the record its owner just let it see
        spec = spec_of((node or {}).get("body"))
        if node is None or node.get("by") != owner or spec is None or _ended(states, owner):
            raise Refused("not_found")
        name = title(spec)
        if digest(rid, spec) != seen:
            return {"status": "no", "title": name, "why": "This changed after the page opened. Open the link again."}
        why = fits(spec, self.own_hosts, self.gateway)
        if why:
            return {"status": "no", "title": name, "why": "Claude has to fix this first: " + why}
        if budget and not inference.supported(spec):
            raise Refused("bad_budget")
        if inference.supported(spec) and group is not None:
            raise Refused("personal_only")
        key = key.strip()
        why, checked = self._try(spec, key, owner)
        if why:
            return {"status": "no", "title": name, "why": why}
        return self._keep(rid, owner, spec, key, (group, gname), seen, name, checked, who, budget=budget, purpose=purpose)

    def _keep(self, rid: str, owner: str, spec: dict, key: str, extra: tuple, seen: str, name: str, checked,
              person: dict, *, budget=None, purpose="live_notes") -> dict:
        group, gname = extra
        with self._lock:
            ix = self._index()
            old = [r for r, (o, _, h) in ix["c"].items() if r != rid and o == owner and h == spec["host"]]
            if rid not in ix["c"] and sum(o == owner for o, _, _ in ix["c"].values()) - len(old) >= MAX_KEPT:
                return {"status": "no", "title": name,
                        "why": "You have %d connections, the most there can be. Ask Claude to disconnect one." % MAX_KEPT}
            self.b.audit(person, rid, "own.connect", "kept")
            ix["c"][rid] = [owner, group, spec["host"]]          # the index first: a kept key is never left out of it
            self.b.store.put(INDEX, ix)
            self.b.store.put("own-" + rid, {"owner": owner, "spec": spec, "hash": seen, "group": group, "group_name": gname,
                                            "key": key, "generation": uuid.uuid4().hex, "at": int(self.clock()), **({"budget": budget, "purpose": purpose} if budget else {})})
            self._drop(ix, old)                                  # a new key for the same host takes the old one's place
        return {"status": "connected", "title": name, "checked": checked, "replaced": len(old)}

    def _try(self, spec: dict, key: str, owner: str):
        """(why not, or '' ; whether the service said what the key may do)"""
        name = title(spec)
        if not _KEY.fullmatch(key):
            return "Paste the whole key.", False
        why = wrong_host(spec, key)
        if why:
            return why, False
        for start, why in ((KNOWN.get(spec["host"]) or {}).get("refuse_prefix") or {}).items():
            if key.startswith(start):
                return why, False
        try:
            url, params = _url(spec, spec["try"]["call"], spec["try"]["args"])
            code, headers, _ = self._send(spec, url, params, key, owner)
        except Refused as e:
            return {"answer_holds_the_key": name + " sends the key back in its answers, so we won't use it.",
                    "not_reachable": "We can't reach " + spec["host"] + ".",
                    "answer_too_large": name + " sent too much to check the key. Ask Claude to try a smaller read."}.get(
                        e.reason, name + " didn't answer the way we expect. Ask Claude to check the details."), False
        except Failed as e:
            return ("Too many tries. Wait a minute." if e.reason == "too_many" else name + " didn't answer. Try again."), False
        if code in (401, 403):
            return name + " didn't accept this key.", False
        if code == 429:
            return name + " is busy. Try again in a minute.", False
        if not 200 <= code < 300:
            return "%s answered %d. Ask Claude to check the details." % (name, code), False
        return self._too_much(spec, key, headers, owner)

    # ---- the agent's read, through the core ----------------------------------------------------------------------------
    def call(self, s: dict) -> dict:
        d = self._kept(s["record"], s["as"], s["groups"])
        try:
            node, states = self.source.fetch(s["record"], strict=True)   # the record now, as this broker sees it
        except Failed:
            raise Failed("core_unavailable", 30) from None
        if node is None or node.get("by") != d["owner"] or _ended(states, d["owner"]):
            raise Refused("not_found")
        if s.get("own") == "inference" and d.get("kind") == "oauth":
            raise Refused("inference_disabled")
        if d.get("kind") == "oauth":
            from .own_app import spec_of as oauth_spec  # noqa: PLC0415
            if oauth_spec(node.get("body")) is None or digest(s["record"], oauth_spec(node["body"])) != d["hash"]:  # type: ignore[arg-type]  # spec checked just before
                raise Refused("changed")
            return self.oauth.use(s, d)
        if spec_of(node.get("body")) is None or digest(s["record"], spec_of(node["body"])) != d["hash"]:  # type: ignore[arg-type]  # spec checked just before
            raise Refused("changed")
        if s.get("own") == "inference":
            if s["call"] == "chat_tools":
                self._check_tool_consent(s, d)
                events = inference.run(self, s, d, _holds)
                return self._tool_stream(s, d, events) if isinstance(events, GeneratorType) else events
            if s["call"] != "messages":
                return inference.run(self, s, d, _holds)
            # Owner-only, ephemeral status. Never retain prompts or provider errors.
            with self._lock:
                rec = self._personal(s["record"], s["as"], d["hash"])
                if not rec or rec.data != d:
                    raise Refused("changed")
            reason = "ready"
            try:
                return inference.run(self, s, d, _holds)
            except Refused as exc:
                reason = exc.reason if exc.reason in inference.LISTENER_CODES else "unavailable"
                raise
            except Exception:
                reason = "unavailable"
                raise
            finally:
                with self._lock:
                    if len(self._listener_status) >= 1024:
                        self._listener_status.pop(next(iter(self._listener_status)))
                    self._listener_status[s["as"], s["record"]] = (self._revision(rec), self.clock(), reason)
        url, params = _url(d["spec"], s["call"], s["args"])
        code, _, answer = self._send(d["spec"], url, params, d["key"], s["as"])
        if not 200 <= code < 300:
            return {"status": "refused", "reason": "the_service_said_no", "code": code}
        return {"status": "ok", "answer": answer}

    def disconnect(self, rid, owner: str, who: dict) -> dict:
        """the owner's disconnect: an OAuth grant revoked at its provider (best effort), then the secret, tokens or key deleted"""
        rec = self.b.store.get("own-" + rid) if isinstance(rid, str) and _UUID.fullmatch(rid) else None
        if rec is None or rec.data.get("owner") != owner:
            raise Refused("not_found")
        self.b.audit(who, rid, "own.disconnect", "requested")
        with self._lock:
            self._drop(self._index(), [rid])
        return {"status": "disconnected", "rid": rid}

    # ---- the follower --------------------------------------------------------------------------------------------------
    def tick(self) -> int:
        """one pass: a key whose record is gone, or that its owner revoked, is destroyed. A core that does not answer ends
        nothing (the core checks the record before every use)."""
        n = 0
        for rid, (owner, _, _) in list(self._index()["c"].items()):
            try:
                node, states = self.source.fetch(rid, strict=True)   # "gone" only on the core's own not-found
            except Failed:
                continue
            if node is None or node.get("by") != owner or _ended(states, owner):
                try:
                    with self._lock:
                        self._drop(self._index(), [rid])
                except Exception as e:  # noqa: BLE001 — one that cannot be read or deleted now is tried in the next pass; said by kind only
                    log_event("own_end_fault", level="warning", fields={"kind": type(e).__name__})
                    continue
                self.b.audit({"actor": owner, "session": "follower", "role": "broker"}, rid, "own.end",
                             "gone" if node is None else "revoked")
                n += 1
        return n

    def start(self, every: int = 60) -> threading.Thread:
        def loop():
            while True:
                try:
                    self.tick()
                except Exception:  # noqa: BLE001 — the follower never dies; the next pass tries again
                    log_event("own_follow_fault", level="warning", fields={})
                time.sleep(every)
        t = threading.Thread(target=loop, name="own-key-follower", daemon=True)
        t.start()
        self.oauth.start()
        return t


def _words() -> dict:
    from .own_app import WORDS  # noqa: PLC0415
    return WORDS


COMMON = {"v", "own", "as", "groups", "sent_at", "nonce", "record", "call", "args"}


def shape(s) -> bool:
    if not isinstance(s, dict) or s.get("v") != 1 or s.get("own") not in ("call", "inference") or set(s) != COMMON:
        return False
    if s["own"] == "inference" and (s["call"] not in ("messages", "web_search", "chat", "chat_tools") or s["groups"]):
        return False
    g = s["groups"]
    return isinstance(s["as"], str) and bool(_UUID.fullmatch(s["as"])) and isinstance(g, list) and len(g) <= 500 \
        and all(isinstance(x, str) and _UUID.fullmatch(x) for x in g) and isinstance(s["nonce"], str) and len(s["nonce"]) <= 64 \
        and isinstance(s["record"], str) and isinstance(s["call"], str)


def _answered(fn, words=None):
    """words: the fixed sentence of each reason, answered beside it as `why` (the OAuth page's routes)"""
    def said(body, status=200):
        return JSONResponse(body, status, headers={"Cache-Control": "no-store"})
    try:
        result = fn()
        if isinstance(result, GeneratorType):
            return StreamingResponse(result, media_type="application/x-ndjson",
                                     headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
        return said(result)
    except Refused as e:
        extra = {"why": words[e.reason]} if words and e.reason in words else {}
        return said({"status": "refused", "reason": e.reason, **extra}, 404 if e.reason == "not_found" else 409)
    except Failed as e:
        return said({"status": "failed", "reason": e.reason, "retry_after": e.retry_after}, 503)
    except StoreUnavailable:
        return said({"status": "failed", "reason": "store_unavailable", "retry_after": 30}, 503)


def build(broker, door=None, *, own: Optional[OwnKeys] = None) -> APIRouter:
    """the three routes. With no request door there is no core to read records from or check signatures with: they answer 503."""
    router = APIRouter()
    source = getattr(door, "grants", None)
    if own is None and source is not None:
        host = httpx.URL(broker.settings.product_redirect).host      # this deployment's own public name is no service
        own = OwnKeys(broker, source, own_hosts=(host,) if host else ())
    router.own = own

    def no(status, detail):
        return JSONResponse({"detail": detail}, status, headers={"Cache-Control": "no-store"})

    async def read(request: Request):
        raw = bytearray()
        async for chunk in request.stream():
            raw += chunk
            if len(raw) > MAX_BODY:
                return None
        try:
            return json.loads(bytes(raw))
        except (ValueError, RecursionError):
            return {}

    @router.post("/api/own/{rid}/view")
    async def own_view(rid: str, request: Request):
        who = broker.identity(request, {"human"})
        if own is None:
            return no(503, "Not configured")
        body = await read(request)
        return await run_in_threadpool(_answered, lambda: own.page(rid, who["actor"], body), _words())

    @router.post("/api/own/{rid}/connect")
    async def own_connect(rid: str, request: Request):
        who = broker.identity(request, {"human"})
        if own is None:
            return no(503, "Not configured")
        body = await read(request)
        return await run_in_threadpool(_answered, lambda: own.connect(rid, who["actor"], body, who), _words())

    @router.post("/api/own/callback")
    async def own_callback(request: Request):
        who = broker.identity(request, {"human"})
        if own is None:
            return no(503, "Not configured")
        body = await read(request)
        return await run_in_threadpool(_answered, lambda: own.oauth.callback(body, who), _words())

    @router.post("/api/own/{rid}/disconnect")
    async def own_disconnect(rid: str, request: Request):
        who = broker.identity(request, {"human"})
        if own is None:
            return no(503, "Not configured")
        return await run_in_threadpool(_answered, lambda: own.disconnect(rid, who["actor"], who), _words())

    @router.post(PATH)
    async def own_call(request: Request):
        if door is None or own is None:
            return no(503, "No request door configured")
        raw = bytearray()
        async for chunk in request.stream():
            raw += chunk
            if len(raw) > MAX_BODY:
                return no(413, "Body too large")
        try:
            s = door.verify(bytes(raw), request.headers.get("brain-signature", ""), request.headers.get("brain-signature-pq", ""))
        except PermissionError:
            log_event("own_refused", level="warning", fields={"kind": "signature"})
            return no(401, "Signature refused")
        if not shape(s):
            return no(400, "Not an own call")
        out = await run_in_threadpool(_answered, lambda: own.call(s))
        log_event("own_answered", fields={"verb": s["own"], "code": out.status_code})
        return out

    return router
