"""connections/catalog.py · the Connections the broker runs, read from the brain core.

A Connection is the body of a node (broker.v1 `connection`) that a Package brought for the whole brain. No setting
says where they are: the broker asks the brain which it may use (GET /v1/walk, kind `see`, dir `out`) and reads
each node (GET /v1/node/<id>) as its own identity, the way it reads a Grant, at start and every 60 s on the follower thread.

A Connection runs only when the core answers it `vouched` (its current revision was written by the operator or by a seed landing),
or when its whole body is the one its image pin holds by sha256 (`body_pinned`),
and its body fits broker.v1 (`fits`). One that fails either is not run, and its name (or id) is in a log line; the others run.
Two Connections with one name: neither runs. The core never sends a Connection in a request.

Pinned hosts: a Connection runs only when its name is in the
deployment's connection_pins.v1.json (VEXA_CONNECTIONS_PINS_FILE, else the image's own) and its host and key_header equal that pin (`pinned`). The brain says what a Connection may
call; where a Person's key goes is the broker's reviewed config, so an edit of the Connection node cannot move it. `get` checks
the pin again on every use.

Declared in the brain, pinned by hash. A service call's whole declaration and a hook's block (its keep) are
written once, on the Connection node in the brain; the image pins only their sha256 (`service.calls.<call>`, `hook`; digest).
They are used only while the declaration is current (`current`): the last read of the brain succeeded and is at most FRESH seconds old.
A failed read stops that at once; the next use reads the brain again (at most once per REREAD seconds), so a core that is back answers
at once and a core that is away is refused. No list is kept past a failed read, and none is a default.

One file, longer than most: all that can keep a Connection from running stands here, so whoever asks why one does not run reads one file.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Optional

import httpx

from ..door.signed import NAME as _NAME, UUID as _UUID
from . import hook_specs, limits, own_address
from .core import Core, Failed, body_of
from ..obs import log_event

CALL_SENDS = re.compile(r"(^|[._-])send([._-]|$)")
HOST = re.compile(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*\.[a-z]{2,63}")
CPATH = re.compile(r"/[A-Za-z0-9_./{}:-]{0,255}")
#: a `.` or `..` segment: the client resolves it before sending, so a path holding one is not the path that was checked
DOTS = re.compile(r"(^|/)\.{1,2}(/|$)")
ARG = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]{0,63}")
NOCOOKIE = re.compile(r"(?i)cookie|session")
#: a parameter that makes the service mail people (Google Calendar's update and notification switches): never an argument, a fixed
#: value or a template key
NOTIFY = re.compile(r"(?i)send(updates|notifications)")
HEADER = re.compile(r"[A-Za-z][A-Za-z0-9-]{0,63}")
BADHEADER = re.compile(r"(?i)host|content-.*")
#: a fixed header beside the key: only a version, such as example-api-version. One shape for a person's own
#: Connection and one a Package brought: the same check, not a second key path
_VERSION_NAME = re.compile(r"(?i)[a-z][a-z0-9-]{0,56}version")
_VERSION_VALUE = re.compile(r"[A-Za-z0-9._-]{1,40}")
#: names a fixed header does not have: a key, a credential, a cookie or session, or one that reroutes the request
_NOT_FIXED = re.compile(r"(?i)authorization|.*(key|token|auth|secret|cookie|session|override|forward|proxy).*")
MAX_FIXED_HEADERS = 2                   # and each says only a version
_KPATH = re.compile(r"\$?[A-Za-z0-9_]{1,64}(\.\$?[A-Za-z0-9_]{1,64}){0,15}")   # each segment may start with one $ ($host)
_NEED = re.compile(r"[A-Za-z0-9:/._-]{1,200}")
_HOOK = re.compile(r"/hooks/[a-z0-9][a-z0-9_.-]{0,63}")
CONNECTION_KEYS = {"title", "kind", "name", "host", "auth", "key_header", "headers", "grant_days", "sign_in", "hook", "calls", "credential"}
_PROVIDER = re.compile(r"[a-z][a-z0-9_]{0,63}")   # `credential.provider`: the opaque store name of a person's OAuth grants
CREDENTIAL_KEYS = {"provider", "oauth2"}
OAUTH2_POINTS = ("authorize", "token")   # broker.v1 `oauth2`: its two https endpoints
OAUTH2_KEYS = {"client", "scopes", "params", "account", *OAUTH2_POINTS}   # params alone may be left out
#: where each endpoint sits in a client's allow-list (oauth_clients.v1 names the exchange endpoint `exchange`)
PIN_POINT = dict(zip(OAUTH2_POINTS, ("authorize", "exchange"), strict=False))
#: broker.v1's own allow-list per client (the same as broker.schema.json#/$defs/oauth2's allOf): the endpoints a Connection
#: may name for that client and the scopes it may ask for, enumerated (an allow-list, never a deny-list: a scope not named here is
#: refused, so gmail.modify, gmail.settings.*, gmail.insert, chat.*, MailboxSettings.*, Chat.* and *.Shared never run). A
#: deployment's oauth_clients.v1 file narrows this further (its endpoints and scopes are subsets of these); it can never widen it.
#: gmail.compose and Mail.ReadWrite can send a draft: for them the call path rule (SENDS) is the send barrier.
GOOGLE_SCOPES = tuple("https://www.googleapis.com/auth/" + s for s in (
    "calendar.readonly", "calendar.events.readonly", "calendar.calendarlist.readonly", "gmail.readonly",
    "gmail.compose")) + ("openid", "email", "profile")
MICROSOFT_SCOPES = tuple("https://graph.microsoft.com/" + s for s in (
    "Mail.Read", "Mail.ReadWrite", "Calendars.Read", "User.Read")) + ("offline_access", "openid", "profile", "email")
CONTRACT_CLIENTS = {
    "google": {"authorize": ("https://accounts.google.com/o/oauth2/v2/auth",),     # as in shared/contracts/broker/broker.schema.json#oauth2/allOf/0/then/properties/authorize/const
               "exchange": ("https://oauth2.googleapis.com/token",),
               "scopes": frozenset(GOOGLE_SCOPES)},
    "microsoft": {"authorize": tuple("https://login.microsoftonline.com/%s/oauth2/v2.0/authorize" % t
                                     for t in ("common", "organizations", "consumers")),
                  "exchange": tuple("https://login.microsoftonline.com/%s/oauth2/v2.0/token" % t
                                    for t in ("common", "organizations", "consumers")),
                  "scopes": frozenset(MICROSOFT_SCOPES)},
    # each company has an address of its own besides (own_address.py). `api` opens what the person themselves may see and do there; nothing smaller calls a package
    "salesforce": {"authorize": ("https://login.salesforce.com/services/oauth2/authorize",),
                   "exchange": ("https://login.salesforce.com/services/oauth2/token",),
                   "scopes": frozenset(("api", "refresh_token"))},
}
#: where a `sign_in` block may send a person: sign_in.py trades the code with this client, so an address of no other service
SIGN_IN_AT = CONTRACT_CLIENTS["google"]["authorize"]
#: a call path that sends or reaches past one call (broker.v1 call `path`, any case): a send, sendMail, reply, replyAll or forward
#: segment, an event answer that mails the organizer or attendees (accept, decline, tentativelyAccept, cancel), mail forwarding
#: and inbox rules (forwarding addresses, autoForwarding, messageRules), a batch ($batch, %24batch) that
#: would carry other calls inside it, each after / or : or . (microsoft.graph.sendMail); and a chat's or channel's messages. Mail and
#: messages are drafts only. Checked on the declared path and again on the filled path, decoded (declared_call.fill).
SENDS = re.compile(r"(?i)[/:.](send|sendmail|reply|replyall|forward|forwarding(?:addresses)|autoforwarding|messagerules|accept|decline|"
                   r"tentativelyaccept|cancel|(\$|%24)?batch)"
                   r"([/:.?]|$)|[/:.](chats|channels)[/:.](.*[/:.])?messages([/:.?]|$)")
_CLIENT = re.compile(r"[a-z][a-z0-9_]{0,31}")
_HTTPS = re.compile(r"https://(?P<host>[a-z0-9.-]{1,253})(/[A-Za-z0-9_./~-]{0,255})?")
_SCOPE = re.compile(r"[A-Za-z0-9:/._-]{1,200}")
#: the authorize parameters the engine sets itself; `params` may not name one
OAUTH2_OWN = {"client_id", "redirect_uri", "response_type", "scope", "state", "code_challenge", "code_challenge_method"}
CALL_KEYS = {"method", "path", "args", "money", "stream", "open", "first", "fixed", "needs", "cap", "keep", "form", "answer", "types", "max_bytes",
             "bind", "body", "query"}
COMPOSE_ARGS = frozenset({"to", "cc", "subject", "body", "thread", "in_reply_to", "references"})
COMPOSE_NEEDS = frozenset({"to", "body"})
_POINTER = re.compile(r"(/[A-Za-z0-9_-]{1,64}){1,8}")
_PLACE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_.-]{0,63})\}")
HOOK_PLACES = ("hook.url", "hook.token")
_TKEY = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]{0,63}")
_TYPE = re.compile(r"[a-z]+/[a-z0-9.+-]{1,64}")
MAX_BYTES_CEILING = 536870912   # as in shared/contracts/broker/broker.schema.json#max_bytes/maximum
EVERY = 60                              # seconds between two reads of all Connections from the Brain
#: how often only the list is asked for, and with it what the Keepers set (limits.py): so soon a Setting, and a Connection that is new, count
EVERY_LIMITS = 5   # as in shared/contracts/broker/broker.schema.json#limits_asked_every
#: a declaration is current while the last read of the brain succeeded and is at most this old: the follower reads every EVERY s,
#: so one slow round passes and two missed ones do not
FRESH = 2 * EVERY + 30
#: when it is not current, a use reads the brain again, at most once per this many seconds
REREAD = 10
_RELAY_PATH = re.compile(r"/[A-Za-z0-9_./{}-]{0,200}")
#: the deployment's own list, else the one the image ships
PINS_FILE = Path(os.environ.get("VEXA_CONNECTIONS_PINS_FILE") or Path(__file__).parents[1] / "outside" / "connection_pins.v1.json")


def _pin_ok(name, p) -> bool:
    """A call pin {host, key_header}, or a hand-out pin {host: null, key_header: null, hand_out_to: [caller, ...]}: a kind whose
    secret is kept and answered only to the callers named (held/door.py); a hand-out pin never runs a call."""
    if not (isinstance(name, str) and _NAME.fullmatch(name) and isinstance(p, dict)):
        return False
    held = {"hand_out_to", "ticket_by", "ticket_for"} & set(p)
    if held:
        # a hand-out pin, a ticket pin (ticket_by: who may ask a ticket; ticket_for: who may redeem one), or both; the two
        # ticket lists come together, and nobody both asks and redeems (held-connections.v1 § ticket)
        if not set(p) <= {"host", "key_header", "hand_out_to", "ticket_by", "ticket_for"} \
                or ("ticket_by" in p) != ("ticket_for" in p) or p["host"] is not None or p["key_header"] is not None:
            return False
        if not all(isinstance(p[k], list) and 0 < len(p[k]) <= 8 and all(isinstance(c, str) and _NAME.fullmatch(c) for c in p[k])
                   and len(set(p[k])) == len(p[k]) for k in held):
            return False
        # nobody both asks and redeems, and no hand-out caller asks tickets (keep the two doors apart)
        return not (set(p.get("ticket_by") or ()) & (set(p.get("ticket_for") or ()) | set(p.get("hand_out_to") or ())))
    return set(p) == {"host", "key_header"} and isinstance(p["host"], str) and (p["host"] == own_address.PLACE or bool(HOST.fullmatch(p["host"]))) \
        and (p["key_header"] is None or (isinstance(p["key_header"], str) and bool(HEADER.fullmatch(p["key_header"]))
                                         and not BADHEADER.fullmatch(p["key_header"])
                                         and not NOCOOKIE.search(p["key_header"])))


def _is_uuid(x) -> bool:
    return isinstance(x, str) and _UUID.fullmatch(x) is not None


#: a public pin's methods: reads with no body
PUBLIC_METHODS = ("GET", "HEAD")
#: a public pin's literal path: no `{place}`, query, fragment, dot segment or SENDS
_PUBLIC_PATH = re.compile(r"/[A-Za-z0-9_./~-]{0,255}")


def _public_path_ok(x) -> bool:
    return isinstance(x, str) and bool(_PUBLIC_PATH.fullmatch(x)) and not DOTS.search(x) and not SENDS.search(x) \
        and "//" not in x


def _public_ok(v) -> bool:
    """a pin's `public` (keyless; calls/public.py): {methods: GET and/or HEAD, paths: 1-16 exact literal paths, keep: "status",
    callers: 1-8 automation ids}; the pin's key_header is null and it has no service, hand_out_to, relay or hook"""
    if not isinstance(v, dict) or set(v) != {"methods", "paths", "keep", "callers"}:
        return False
    m, pa, c = v["methods"], v["paths"], v["callers"]
    return isinstance(m, list) and 1 <= len(m) <= 2 and len(set(map(str, m))) == len(m) and all(x in PUBLIC_METHODS for x in m) \
        and isinstance(pa, list) and 1 <= len(pa) <= 16 and len(set(map(str, pa))) == len(pa) and all(_public_path_ok(x) for x in pa) \
        and v["keep"] == "status" \
        and isinstance(c, list) and 1 <= len(c) <= 8 and len(set(map(str, c))) == len(c) and all(_is_uuid(x) for x in c)


def public_pin(name, pins=None) -> Optional[dict]:
    """the `public` pin of a Connection name, or None (calls/public.py)"""
    pins = PINS if pins is None else pins
    p = pins.get(name) if isinstance(name, str) else None
    return p.get("public") if isinstance(p, dict) else None


def _sha(x) -> bool:
    return isinstance(x, str) and re.fullmatch(r"[0-9a-f]{64}", x) is not None


def bare(x):
    """the list with each sum written `sha256:<hex>` as the bare hex that a pin is compared by; every other value as it stands"""
    if isinstance(x, dict):
        return {k: bare(v) for k, v in x.items()}
    if isinstance(x, list):
        return [bare(v) for v in x]
    return x[7:] if isinstance(x, str) and x.startswith("sha256:") and _sha(x[7:]) else x


def digest(body) -> str:
    """the sha256 a pin holds of a declaration: its JSON with sorted keys and no spaces, so the order it is stored in does not matter.
    Everybody who writes or compares a sum of a list does it by this"""
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


#: the most calls a person-key pin lists
MAX_PERSON_CALLS = 64


def _calls_ok(calls, most=MAX_PERSON_CALLS) -> bool:
    """a pin's `calls`: {call: sha256 of its whole declaration as written on the Connection node in the brain}"""
    return isinstance(calls, dict) and 1 <= len(calls) <= most \
        and all(isinstance(c, str) and _NAME.fullmatch(c) and not CALL_SENDS.search(c) and _sha(p) for c, p in calls.items())


def body_pinned(body, pins=None) -> bool:
    """True when the image pin of body's name holds a `body` sha256 (a person pin, with its calls) equal to the sha256 of the whole
    Connection body as read now: host, auth, credential (OAuth client, endpoints, scopes), sign_in, grant_days, headers, hook and
    calls, every field. Such a node runs though no operator vouches its current revision: what
    runs is byte for byte the reviewed body, so an edit to it runs only once a reviewed broker roll pins the new body. A body that
    differs in any field needs the operator's vouch, as before."""
    pins = PINS if pins is None else pins
    p = pins.get(body.get("name")) if isinstance(body, dict) and isinstance(body.get("name"), str) else None
    return isinstance(p, dict) and isinstance(p.get("body"), str) and "calls" in p and digest(body) == p["body"]


def person_pinned(conn, pins=None) -> str:
    """'' when the image pin of conn's name is a person's call pin (it lists `calls`; no service, public or hand-out), else
    `not_a_person_connection`: the doors that send a person's key or id token (sign-in, stream, bytes) serve only those, so a
    sign_in block an install puts on a service Connection sends nobody's token there"""
    pins = PINS if pins is None else pins
    p = pins.get(conn.get("name")) if isinstance(conn, dict) and isinstance(conn.get("name"), str) else None
    if not isinstance(p, dict) or "calls" not in p or {"service", "public", "hand_out_to"} & set(p):
        return "not_a_person_connection"
    return ""


def call_pinned(conn, name, pins=None) -> str:
    """'' when the image pin of conn's name is a service or public pin (those calls have their own pins: calls/service.py,
    calls/public.py), or lists call `name` under `calls` with the sha256 of the call's whole declaration as read now, and the
    pin's `provider` is the Connection's credential.provider (both absent where it keeps no account tokens); else `call_unpinned`.
    A call on a person's key runs only as the reviewed broker config pinned it: a call an
    install adds or changes later, a DELETE on the pinned host say, runs for no one until a reviewed broker roll pins it, whatever
    the person's Grant covers. Decided from the image pin alone, never from the body's `auth`, which the same install writes."""
    pins = PINS if pins is None else pins
    p = pins.get(conn.get("name")) if isinstance(conn, dict) and isinstance(conn.get("name"), str) else None
    if not isinstance(p, dict):
        return "call_unpinned"
    if "service" in p or "public" in p:
        return ""
    want = (p.get("calls") or {}).get(name) if isinstance(name, str) else None
    c = (conn.get("calls") or {}).get(name) if isinstance(name, str) else None
    cr = conn.get("credential")
    if want is None or not isinstance(c, dict) or digest(c) != want \
            or p.get("provider") != (cr.get("provider") if isinstance(cr, dict) else None):
        return "call_unpinned"
    return ""


def _pin_callers_ok(callers) -> bool:
    return isinstance(callers, dict) and 1 <= len(callers) <= 8 \
        and all(_is_uuid(a) and isinstance(c, dict) and {"sha256", "mapping", "mapping_sha256"} <= set(c) <= {"sha256", "mapping", "mapping_sha256", "run_as"}
                and _is_uuid(c["mapping"]) and _sha(c["sha256"]) and _sha(c["mapping_sha256"]) and ("run_as" not in c or _is_uuid(c["run_as"]))
                for a, c in callers.items())


def _service_ok(v) -> bool:
    """a pin's `service`: {calls: {call: sha256}, run_as, callers: {automation id: {sha256, mapping, mapping_sha256[, run_as]}}[, key][, key_from]},
    a caller's own run_as, where given, is the identity that caller runs as in place of the pin's (one Connection read by automations that
    run as different identities).
    at least one of each. A call's sha256 is of its whole declaration as written in the brain (service_key.digest): the declaration
    itself is read from the brain, not copied here. `key` what the key must start with, where its service marks a
    limited key so (calls/service.py). `key_from` is checked against the whole file (_lenders_ok)"""
    if not isinstance(v, dict) or not {"calls", "run_as", "callers"} <= set(v) <= {"calls", "run_as", "callers", "key", "key_from"}:
        return False
    return _calls_ok(v["calls"], 8) and _is_uuid(v["run_as"]) and _pin_callers_ok(v["callers"]) \
        and ("key" not in v or isinstance(v["key"], str) and re.fullmatch(r"[A-Za-z0-9_]{3,32}", v["key"]) is not None)


def _lenders_ok(pins: dict) -> None:
    """ValueError naming the pin when a service pin's `key_from` (the pin whose key file it reads, calls/service.py) is not another
    service pin of this file for the same upstream: the same host and key_header, no `key_from` of its own (no chains), and, where
    the lender pins a limited key (`key`), the same `key` on the borrower, so a borrowed key is held to the lender's shape too"""
    for name, p in pins.items():
        lender_name = p["service"].get("key_from") if isinstance(p, dict) and isinstance(p.get("service"), dict) else None
        if lender_name is None:
            continue
        found = pins.get(lender_name) if isinstance(lender_name, str) and lender_name != name else None
        lender: dict = found if isinstance(found, dict) else {}
        sv = lender.get("service")
        if not isinstance(sv, dict) or "key_from" in sv or (lender["host"], lender["key_header"]) != (p["host"], p["key_header"]) \
                or sv.get("key", p["service"].get("key")) != p["service"].get("key"):
            raise ValueError("connection_pins.v1.json: bad key_from " + repr(name))


def service_pin(name, pins=None) -> Optional[dict]:
    """the `service` pin of a Connection name, or None: a Connection that runs on its own key (calls/service.py)"""
    pins = PINS if pins is None else pins
    p = pins.get(name) if isinstance(name, str) else None
    return p.get("service") if isinstance(p, dict) else None


def has_place(path: str) -> bool:
    """a call path with a `{name}` place (a service call's path is fixed: none)"""
    return _PLACE.search(path) is not None


def hook_pin(name, pins=None) -> Optional[str]:
    """the sha256 of the `hook` block a Connection declares (its keep: the fields a hook fact keeps), or None: no hook of that
    Connection writes to the brain"""
    pins = PINS if pins is None else pins
    p = pins.get(name) if isinstance(name, str) else None
    return p.get("hook") if isinstance(p, dict) else None


def _relay_ok(p) -> bool:
    rl = p.get("relay", {}) if isinstance(p, dict) else None
    return isinstance(rl, dict) and len(rl) <= 16 and all(isinstance(c, str) and _NAME.fullmatch(c) and isinstance(v, str)
                                                          and _RELAY_PATH.fullmatch(v) for c, v in rl.items()) \
        and not ("relay" in p and "hand_out_to" in p)


def _check_unkept(name, p) -> None:
    """`unkept` names calls the same pin lists, each once"""
    un = p.get("unkept")
    if "unkept" in p and not (isinstance(un, list) and 1 <= len(un) <= 16 and isinstance(p.get("calls"), dict)
                              and all(isinstance(c, str) and c in p["calls"] for c in un) and len(set(un)) == len(un)):
        raise ValueError("connection_pins.v1.json: bad unkept " + repr(name))


def _check_pin(name, p) -> None:
    if isinstance(p, dict) and "public" in p and (set(p) != {"host", "key_header", "public"} or p["key_header"] is not None
                                                  or not _public_ok(p["public"])):
        raise ValueError("connection_pins.v1.json: bad public " + repr(name))
    if not _relay_ok(p):
        raise ValueError("connection_pins.v1.json: bad relay " + repr(name))
    if isinstance(p, dict) and {"ticket_by", "ticket_for"} & set(p) and {"service", "hook", "calls", "relay", "public"} & set(p):
        raise ValueError("connection_pins.v1.json: bad ticket pin " + repr(name))
    sv = isinstance(p, dict) and "service" in p
    if sv and ("hand_out_to" in p or not _service_ok(p["service"])):
        raise ValueError("connection_pins.v1.json: bad service " + repr(name))
    if "hook" in p and ("hand_out_to" in p or not _sha(p["hook"])):
        raise ValueError("connection_pins.v1.json: bad hook " + repr(name))
    if "calls" in p and ({"service", "public", "hand_out_to"} & set(p) or not _calls_ok(p["calls"])):
        raise ValueError("connection_pins.v1.json: bad calls " + repr(name))
    if "body" in p and ("calls" not in p or not _sha(p["body"])):
        raise ValueError("connection_pins.v1.json: bad body " + repr(name))
    _check_unkept(name, p)
    if "provider" in p and ("calls" not in p or not (isinstance(p["provider"], str) and _PROVIDER.fullmatch(p["provider"]))):
        raise ValueError("connection_pins.v1.json: bad provider " + repr(name))
    if not _pin_ok(name, {k: v for k, v in p.items() if k not in ("service", "relay", "hook", "public", "calls", "provider", "body", "unkept")}):
        raise ValueError("connection_pins.v1.json: bad pin " + repr(name))


def load_pins(path=PINS_FILE) -> dict:
    """{name: {host, key_header[, hand_out_to][, service][, hook][, relay][, public][, calls][, provider][, body][, unkept]}} from the image's pin file (a service's `key_from`: _lenders_ok); ValueError (the boot stops) when it is
    not connection_pins.v1. relay (owner's relay doors): {call: path} on a call pin, the only calls a stream, a bytes call
    or a relay request may make on that Connection, each with the one path it must declare; a Connection with no relay list makes none. unkept: the reads whose answers are never stored
    (calls/request.py)."""
    return read_pins(json.loads(Path(path).read_text(encoding="utf-8")))


def read_pins(d) -> dict:
    """load_pins for a document already read. A sum in it is 64 hex digits, alone or after `sha256:`"""
    d = bare(d)
    pins = d.get("connections") if isinstance(d, dict) and d.get("contract") == "connection_pins.v1" else None
    if not isinstance(pins, dict):
        raise ValueError("connection_pins.v1.json: not connection_pins.v1")
    for name, p in pins.items():
        _check_pin(name, p)
    _lenders_ok(pins)
    return {n: dict(p) for n, p in pins.items()}


def hand_out_to(kind, pins=None) -> tuple:
    """The callers a kept kind's secret may be answered to: its hand-out pin's list, else none."""
    pins = PINS if pins is None else pins
    p = pins.get(kind) if isinstance(kind, str) else None
    return tuple(p["hand_out_to"]) if isinstance(p, dict) and "hand_out_to" in p else ()


def ticket_pin(kind, pins=None) -> tuple:
    """(ticket_by, ticket_for) of a kept kind's ticket pin: who may ask a ticket and who may redeem one; ((), ()) when none."""
    pins = PINS if pins is None else pins
    p = pins.get(kind) if isinstance(kind, str) else None
    if not isinstance(p, dict) or "ticket_by" not in p:
        return (), ()
    return tuple(p["ticket_by"]), tuple(p["ticket_for"])


PINS = load_pins()


def pins_of(document: dict):
    """The pins of a newer list of the outside, checked; the call it answers puts them in place (outside/signed_list.py)."""
    pins = read_pins(document)

    def place() -> None:
        global PINS
        PINS = pins
    return place


OAUTH_CLIENTS = "oauth_clients.v1"
CLIENT_KEYS = {"authorize", "exchange", "scopes", "params", "connections", "unechoed"}
_PREFIX = re.compile(r"/[A-Za-z0-9_.:-]{1,64}(/[A-Za-z0-9_.:-]{1,64}){0,15}/?")


def _contract_scope(client: str, x) -> bool:
    c = CONTRACT_CLIENTS.get(client)
    return c is not None and isinstance(x, str) and bool(_SCOPE.fullmatch(x)) and x in c["scopes"]


def _prefix(x) -> bool:
    return isinstance(x, str) and bool(_PREFIX.fullmatch(x)) and not SENDS.search(x) and not DOTS.search(x)


def resolved(path: str) -> str:
    """the path with its `.` and `..` segments removed the way the HTTP client (httpx) removes them before sending"""
    out: list = []
    for seg in path.split("/")[1:]:
        if seg == "..":
            out = out[:-1]
        elif seg != ".":
            out.append(seg)
    return "/" + "/".join(out)


def under(path: str, prefixes) -> bool:
    """a call path, resolved as it is sent, at one of a Connection's paths (oauth_clients.v1 `connections.<name>.paths`): an entry
    ending in / is a prefix (the path is that prefix without its /, or below it); any other entry is one exact path"""
    path = resolved(path)
    return any(path == p[:-1] or path.startswith(p) if p.endswith("/") else path == p for p in prefixes)


def _named(client: str, ceiling: list, name, n) -> bool:
    """one Connection name's entry of a client: {scopes, paths}, its scopes within the client's ceiling, its paths exact paths or
    prefixes (ending in /), none of which sends"""
    return isinstance(name, str) and bool(_NAME.fullmatch(name)) and isinstance(n, dict) and set(n) == {"scopes", "paths"} \
        and isinstance(n["scopes"], list) and 1 <= len(n["scopes"]) <= 32 and all(isinstance(x, str) and x in ceiling for x in n["scopes"]) \
        and isinstance(n["paths"], list) and 1 <= len(n["paths"]) <= 16 and all(_prefix(x) for x in n["paths"])


def _client_params_ok(pa) -> bool:
    return isinstance(pa, dict) and len(pa) <= 16 and all(
        isinstance(k, str) and ARG.fullmatch(k) and k not in OAUTH2_OWN and not NOCOOKIE.search(k) and not NOTIFY.fullmatch(k) and isinstance(v, list)
        and v and all(isinstance(x, str) and len(x) <= 200 for x in v) for k, v in pa.items())


def _client_conns_ok(name, p: dict) -> bool:
    return isinstance(p["connections"], dict) and 1 <= len(p["connections"]) <= 64 \
        and all(_named(name, p["scopes"], k, v) for k, v in p["connections"].items()) \
        and isinstance(p.get("unechoed", []), list) and all(isinstance(x, str) and x in p["scopes"] for x in p.get("unechoed", []))


def _client_ok(name, p) -> bool:
    c: Any = CONTRACT_CLIENTS.get(name)
    ok: Any = c is not None and isinstance(p, dict) and {"authorize", "exchange", "scopes", "params", "connections"} <= set(p) <= CLIENT_KEYS
    ok = ok and all(isinstance(p[k], list) and p[k] and all(_https(u) and u in c[k] for u in p[k]) for k in PIN_POINT.values())
    ok = ok and isinstance(p["scopes"], list) and p["scopes"] and all(_contract_scope(name, x) for x in p["scopes"])
    return bool(ok and _client_params_ok(p["params"]) and _client_conns_ok(name, p))


def load_oauth_clients(path) -> dict:
    """{client: {authorize, exchange, scopes, params, connections, unechoed}} from the deployment's oauth_clients.v1 file (settings:
    VEXA_OAUTH_CLIENTS_FILE), ValueError (the boot stops) when it is not oauth_clients.v1 or widens broker.v1's allow-list. Per client
    the endpoints a Connection may name, the scope ceiling (what that client may ask for), each extra authorize parameter's allowed
    values, per Connection name the scopes it may ask for and the path prefixes it may call (`connections`; a name not listed does
    not run on this client), and the scopes the client's token answer never echoes (within the ceiling). No path: no client, so no
    OAuth is used."""
    if not path:
        return {}
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    clients = d.get("clients") if isinstance(d, dict) and d.get("contract") == OAUTH_CLIENTS else None
    if not isinstance(clients, dict):
        raise ValueError("the oauth client file is not " + OAUTH_CLIENTS)
    for name, p in clients.items():
        if not _client_ok(name, p):
            raise ValueError("the oauth client file: bad client " + repr(name))
    return {n: dict(p) for n, p in clients.items()}


def held(body, clients: dict) -> str:
    """'' when body's `credential.oauth2` is within its client's allow-list on this deployment (oauth_clients.v1): an endpoint the
    client lists, scopes within its ceiling, each extra authorize parameter one of its allowed values; else what differs, in fixed
    words. Two Connections may share a client; each is held to its own name's entry (`connections`): the scopes it may ask for and
    the path prefixes every one of its calls must sit under, so an edit of one Connection cannot ask for another's scopes or call its
    API."""
    o = ((body or {}).get("credential") or {}).get("oauth2")
    if not isinstance(o, dict):
        return "no oauth2"
    p = clients.get(o.get("client"))
    if p is None:
        return "oauth2 client not allowed"
    for k in OAUTH2_POINTS:
        if o.get(k) not in p[PIN_POINT[k]]:
            return "oauth2 " + k + " not allowed"
    params = o.get("params", {})
    if not all(k in p["params"] and v in p["params"][k] for k, v in params.items()):
        return "oauth2 params not allowed"
    if not set(o.get("scopes") or []) <= set(p["scopes"]):
        return "oauth2 scopes over the ceiling"
    n = p["connections"].get(body.get("name"))
    if n is None:
        return "oauth2 connection not allowed"
    if not set(o.get("scopes") or []) <= set(n["scopes"]):
        return "oauth2 scopes over the ceiling"
    calls = body.get("calls") if isinstance(body.get("calls"), dict) else {}
    if not all(isinstance(c, dict) and isinstance(c.get("path"), str) and under(c["path"], n["paths"]) for c in calls.values()):
        return "oauth2 path not allowed"
    return ""


def unkept(name, call, pins=None) -> bool:
    """whether the pin says that no answer of this call is stored: a repeat of the request reads again"""
    p = (PINS if pins is None else pins).get(name)
    return isinstance(p, dict) and call in p.get("unkept", ())


def relay_pinned(conn, call, pins=None) -> str:
    """'' when the pin of conn (a Connection body that passed `pinned`) lists call as a relay call and the call declares that same
    path, else why in fixed words: the stream, bytes and relay doors make only the calls the reviewed broker config names"""
    pins = PINS if pins is None else pins
    p = pins.get(conn.get("name")) if isinstance(conn, dict) and isinstance(conn.get("name"), str) else None
    want = (p or {}).get("relay", {}).get(call) if isinstance(call, str) else None
    if want is None:
        return "not_a_relay_call"
    c = (conn.get("calls") or {}).get(call)
    if not isinstance(c, dict) or c.get("path") != want:
        return "relay_path"
    return ""


def pinned(body, pins=None) -> str:
    """'' when body's host and key_header equal its name's pin, else what differs, in fixed words."""
    pins = PINS if pins is None else pins
    p = pins.get(body.get("name")) if isinstance(body, dict) and isinstance(body.get("name"), str) else None
    if p is None or "hand_out_to" in p:              # a hand-out pin never runs a call
        return "not pinned"
    if body.get("host") != p["host"]:
        return "pin host"
    if body.get("key_header") != p["key_header"]:
        return "pin key_header"
    return ""


def _scalar(v) -> bool:
    return v is None or isinstance(v, (str, int, float, bool))


def _keep(v) -> bool:
    return isinstance(v, list) and 1 <= len(v) <= 64 and len(set(map(str, v))) == len(v) \
        and all(isinstance(p, str) and _KPATH.fullmatch(p) for p in v)


def _call_name(c) -> bool:
    return isinstance(c, str) and bool(_NAME.fullmatch(c)) and not CALL_SENDS.search(c)


def _take_ok(tk) -> bool:
    return isinstance(tk, dict) and len(tk) <= 4 and all(isinstance(k, str) and ARG.fullmatch(k) and not NOCOOKIE.search(k) and not NOTIFY.fullmatch(k)
                                                          and isinstance(v, str) and _KPATH.fullmatch(v) for k, v in tk.items())


def _bind_entry_ok(arg, r, calls: dict) -> bool:
    if not (isinstance(arg, str) and ARG.fullmatch(arg) and not NOCOOKIE.search(arg) and not NOTIFY.fullmatch(arg)) or not isinstance(r, dict) \
            or not {"call", "at"} <= set(r) or not set(r) <= {"call", "at", "take"} \
            or not _call_name(r["call"]) or not isinstance(calls.get(r["call"]), dict) \
            or calls[r["call"]].get("answer") == "bytes" or calls[r["call"]].get("stream") \
            or not (isinstance(r["at"], str) and _KPATH.fullmatch(r["at"])):
        return False
    return _take_ok(r.get("take", {}))


def _bind_ok(b, calls: dict) -> bool:
    if not isinstance(b, dict) or not 1 <= len(b) <= 4:
        return False
    return all(_bind_entry_ok(arg, r, calls) for arg, r in b.items())


def _bytes_fields(c, calls) -> str:
    """'' when a call's answer, types, max_bytes and bind fit broker.v1 (a bytes call: types and max_bytes, no keep, form, stream or
    open; a bind names declared JSON calls of this connection)."""
    if "answer" in c and c["answer"] not in ("json", "bytes"):
        return "call answer"
    if c.get("answer") != "bytes":
        return "call answer" if {"types", "max_bytes", "bind"} & set(c) else ""
    if {"keep", "form", "stream", "open", "first"} & set(c) or not {"types", "max_bytes"} <= set(c):
        return "call answer"
    t = c["types"]
    if not isinstance(t, list) or not 1 <= len(t) <= 16 or len(set(map(str, t))) != len(t) \
            or not all(isinstance(x, str) and _TYPE.fullmatch(x) for x in t):
        return "call types"
    m = c["max_bytes"]
    if isinstance(m, bool) or not isinstance(m, int) or not 1 <= m <= MAX_BYTES_CEILING:
        return "call max_bytes"
    if "bind" in c and not _bind_ok(c["bind"], calls):
        return "call bind"
    return ""


def _template(t, args, depth, hook_ok) -> bool:
    """a call's `body` or `query` template: an object (query: flat) of at most 32 keys, 3 levels, whose values are scalars or strings holding
    `{name}` places, each a listed argument (or, in a body, one of HOOK_PLACES)"""
    if not isinstance(t, dict) or not 1 <= len(t) <= 32 or depth > 3:
        return False
    for k, v in t.items():
        if not isinstance(k, str) or not _TKEY.fullmatch(k) or NOCOOKIE.search(k) or NOTIFY.fullmatch(k):
            return False
        if isinstance(v, dict):
            if not hook_ok or not _template(v, args, depth + 1, hook_ok):
                return False
        elif isinstance(v, str):
            if len(v) > 512 or any(m.group(1) not in args and not (hook_ok and m.group(1) in HOOK_PLACES)
                                   for m in _PLACE.finditer(v)):
                return False
        elif not _scalar(v) or isinstance(v, float):
            return False
    return True


def uses_hook(t) -> bool:
    if isinstance(t, str):
        return any("{%s}" % p in t for p in HOOK_PLACES)
    return isinstance(t, dict) and any(uses_hook(v) for v in t.values())


def _hook_block(h) -> bool:
    """a Connection's `hook`: the older form {path, signature, keep} (the deployment declares it), or {scheme, spec, keep?}, the hook the
    broker makes for a person on a call's first {hook.*} place (hmac needs `keep`: the paths of the event written to the brain). With
    `token` there may be `stop` {call, args}: the call that ends at the service what it sends here (hooks/connection_hooks.py)"""
    if not isinstance(h, dict):
        return False
    if "scheme" not in h:
        return "path" in h and set(h) <= {"path", "signature", "keep"} and isinstance(h["path"], str) and bool(_HOOK.fullmatch(h["path"])) \
            and ("signature" not in h or h["signature"] in ("t-v1", "webhook.v1")) and ("keep" not in h or _keep(h["keep"]))
    if set(h) - {"scheme", "spec", "keep" if h["scheme"] == "hmac" else "stop"} or not {"scheme", "spec"} <= set(h) or h["scheme"] not in hook_specs.SCHEMES:
        return False
    try:
        hook_specs.check(h["scheme"], h["spec"])
    except ValueError:
        return False
    if h["scheme"] == "hmac":
        return "keep" in h and _keep(h["keep"])
    return True


def _hook_stop_why(body: dict) -> str:
    """`stop` names a call of this Connection, and fills each of its arguments from a header that the hook keeps"""
    h = body["hook"]
    if "stop" not in h:
        return ""
    stop, kept = h["stop"], {n.replace("-", "_") for n in h["spec"]["keep_headers"]}
    if not isinstance(stop, dict) or set(stop) != {"call", "args"} or not isinstance(stop["call"], str) or not isinstance(stop["args"], dict):
        return "hook stop"
    call = body["calls"].get(stop["call"])
    return "" if call and stop["args"] and set(stop["args"]) == set(call.get("args", [])) and set(stop["args"].values()) <= kept else "hook stop"


def _https(v) -> bool:
    """an https endpoint: a public DNS name and a path; no port, credentials, query or fragment"""
    m = _HTTPS.fullmatch(v) if isinstance(v, str) and len(v) <= 512 else None
    return m is not None and bool(HOST.fullmatch(m.group("host")))


def _params(pa) -> bool:
    """extra authorize parameters: at most 16 strings, none the engine sets itself (OAUTH2_OWN), no cookie or session name"""
    return isinstance(pa, dict) and len(pa) <= 16 and all(isinstance(k, str) and ARG.fullmatch(k) and k not in OAUTH2_OWN and not NOTIFY.fullmatch(k)
                                                          and not NOCOOKIE.search(k) and isinstance(v, str) and len(v) <= 200
                                                          for k, v in pa.items())


def _acct_ok(a, calls) -> bool:
    c = calls.get(a.get("call")) if isinstance(a, dict) and isinstance(calls, dict) and isinstance(a.get("call"), str) else None
    return not (not isinstance(a, dict) or set(a) != {"call", "at"} or not _call_name(a["call"]) or not isinstance(c, dict)
                or c.get("method") != "GET" or c.get("stream") or c.get("answer") == "bytes"
                or not isinstance(c.get("path"), str) or _PLACE.search(c["path"])
                or not (isinstance(a["at"], str) and _KPATH.fullmatch(a["at"])))


def _oauth2(o, calls) -> str:
    """'' when a credential's `oauth2` block fits the contract, else what is wrong, in fixed words: the client's name, the two https
    endpoints, the scopes, the extra authorize parameters (none of OAUTH2_OWN), and the one GET call of `calls`, made with no
    arguments, whose answer names the person at a path"""
    if not isinstance(o, dict) or not set(o) <= OAUTH2_KEYS or not OAUTH2_KEYS - {"params"} <= set(o):
        return "oauth2 fields"
    if not isinstance(o["client"], str) or not _CLIENT.fullmatch(o["client"]) or o["client"] not in CONTRACT_CLIENTS:
        return "oauth2 client"
    for k in OAUTH2_POINTS:
        if not _https(o[k]) or o[k] not in CONTRACT_CLIENTS[o["client"]][PIN_POINT[k]]:
            return "oauth2 " + k
    sc = o["scopes"]
    if not isinstance(sc, list) or not 1 <= len(sc) <= 32 or len({str(x) for x in sc}) != len(sc) \
            or not all(_contract_scope(o["client"], x) for x in sc):
        return "oauth2 scopes"
    if not _params(o.get("params", {})):
        return "oauth2 params"
    return "" if _acct_ok(o["account"], calls) else "oauth2 account"


def _top_why(body) -> str:
    if not isinstance(body, dict) or not {"name", "host", "auth", "calls"} <= set(body) or not set(body) <= CONNECTION_KEYS:
        return "fields"
    if "kind" in body and body["kind"] != "Connection":
        return "kind"
    if not isinstance(body["name"], str) or not _NAME.fullmatch(body["name"]):
        return "name"
    if "title" in body and not (isinstance(body["title"], str) and 1 <= len(body["title"]) <= 80):
        return "title"
    if not isinstance(body["host"], str) or not (body["host"] == own_address.PLACE if own_address.client_of(body) else HOST.fullmatch(body["host"])):
        return "host"
    if body["auth"] not in ("none", "service", "person"):
        return "auth"
    return ""


def _credential_why(body: dict) -> str:
    if "credential" in body:
        cr = body["credential"]
        if body["auth"] != "person" or not isinstance(cr, dict) or "provider" not in cr or not set(cr) <= CREDENTIAL_KEYS \
                or not isinstance(cr["provider"], str) or not _PROVIDER.fullmatch(cr["provider"]) \
                or body.get("key_header") is not None or "sign_in" in body \
                or any("account" in (c.get("args") or []) for c in (body.get("calls") or {}).values() if isinstance(c, dict)):
            return "credential"
        if "oauth2" in cr:
            why = _oauth2(cr["oauth2"], body.get("calls"))
            if why:
                return why
    return ""


def fixed_headers_bad(vh, key_header) -> bool:
    """True unless vh is at most two fixed version headers ({name: value}), none the key's header, a credential, a cookie or a
    reroute, names distinct in any case. Read by the `headers` of a Package's Connection and of a person's own alike."""
    return not isinstance(vh, dict) or len(vh) > MAX_FIXED_HEADERS or len({str(n).lower() for n in vh}) != len(vh) or not all(
        isinstance(n, str) and _VERSION_NAME.fullmatch(n) and HEADER.fullmatch(n) and not BADHEADER.fullmatch(n)
        and not _NOT_FIXED.fullmatch(n) and (key_header is None or n.lower() != str(key_header).lower())
        and isinstance(v, str) and _VERSION_VALUE.fullmatch(v) for n, v in vh.items())


def _header_days_why(body: dict) -> str:
    if "key_header" in body:
        h = body["key_header"]
        if not isinstance(h, str) or not HEADER.fullmatch(h) or BADHEADER.fullmatch(h) or NOCOOKIE.search(h):
            return "key_header"
    if "headers" in body:
        if body["auth"] != "service" or fixed_headers_bad(body["headers"], body.get("key_header")):
            return "headers"
    if "grant_days" in body:
        d = body["grant_days"]
        if isinstance(d, bool) or not isinstance(d, int) or not 1 <= d <= 365:
            return "grant_days"
    return ""


def _call_head_why(name, c) -> str:
    if not _call_name(name):
        return "call name"
    if not isinstance(c, dict) or not {"method", "path"} <= set(c) or not set(c) <= CALL_KEYS:
        return "call fields"
    if c["method"] not in ("GET", "POST", "PUT", "PATCH", "DELETE"):
        return "call method"
    if not isinstance(c["path"], str) or not CPATH.fullmatch(c["path"]) or SENDS.search(c["path"]) or DOTS.search(c["path"]):
        return "call path"
    args = c.get("args", [])
    if not isinstance(args, list) or len(args) > 32 or len(set(map(str, args))) != len(args) \
            or not all(isinstance(a, str) and ARG.fullmatch(a) and not NOCOOKIE.search(a) and not NOTIFY.fullmatch(a) for a in args):
        return "call args"
    return ""


def _call_flags_why(c: dict) -> str:
    if "money" in c and c["money"] is not False:
        return "call money"
    if "stream" in c and not isinstance(c["stream"], bool):
        return "call stream"
    if c.get("stream") is True:
        if not isinstance(c.get("open"), str) or len(c["open"]) > 1024:
            return "call open"
    elif "open" in c:
        return "call open"
    return _call_first_why(c)


def _call_first_why(c: dict) -> str:
    """what the answer to a stream call's opening message must hold (calls/feed.py): pairs of a pointer and a value"""
    if "first" not in c:
        return ""
    first = c["first"]
    if c.get("stream") is not True or not isinstance(first, list) or not 1 <= len(first) <= 8:
        return "call first"
    for pair in first:
        if not isinstance(pair, list) or len(pair) != 2 or not isinstance(pair[0], str) or not _POINTER.fullmatch(pair[0]) \
                or not isinstance(pair[1], (str, int, bool)) or len(str(pair[1])) > 256 \
                or (isinstance(pair[1], str) and not set(_PLACE.findall(pair[1])) <= set(c.get("args") or [])):
            return "call first"
    return ""


def _call_fixed_why(c: dict) -> str:
    if "fixed" in c:
        f = c["fixed"]
        if not isinstance(f, dict) or len(f) > 16 or not all(isinstance(k, str) and ARG.fullmatch(k) and not NOCOOKIE.search(k) and not NOTIFY.fullmatch(k)
                                                             and _scalar(v) for k, v in f.items()):
            return "call fixed"
        if set(f) & set(c.get("args", [])):
            return "call fixed"
    return ""


def _call_form_why(c: dict) -> str:
    """a mail form (calls/mail_form.py): `read` on a GET; `compose` on a POST that takes one message's fields and sends that message and its fixed values"""
    form = c.get("form")
    if form is None:
        return ""
    if form == "read":
        ok = c["method"] == "GET"
    else:
        ok = c["method"] == "POST" and COMPOSE_NEEDS <= set(c.get("args", [])) <= COMPOSE_ARGS \
            and not {"body", "query"} & set(c) and "message" not in c.get("fixed", {}) and not has_place(c["path"])
    return "" if ok and not c.get("stream") else "call form"


def _call_limits_why(c: dict) -> str:
    if "needs" in c:
        n = c["needs"]
        if not isinstance(n, list) or len(n) > 16 or len(set(map(str, n))) != len(n) \
                or not all(isinstance(x, str) and _NEED.fullmatch(x) for x in n):
            return "call needs"
    if "cap" in c:
        cap = c["cap"]
        if not isinstance(cap, dict) or set(cap) != {"n", "per"} or isinstance(cap["n"], bool) \
                or not isinstance(cap["n"], int) or not 1 <= cap["n"] <= 10000 or cap["per"] not in ("second", "minute", "hour"):
            return "call cap"
    if "keep" in c and not _keep(c["keep"]):
        return "call keep"
    if "form" in c and c["form"] not in ("read", "compose"):
        return "call form"
    return _call_form_why(c)


def _call_shape_why(c: dict, body: dict) -> str:
    args = c.get("args", [])
    for part in ("body", "query"):
        if part in c:
            if c.get("stream") or c.get("answer") == "bytes" or (part == "query" and c["method"] not in ("GET", "DELETE")) \
                    or (part == "body" and c["method"] in ("GET", "DELETE")) \
                    or not _template(c[part], set(args), 1, part == "body"):
                return "call " + part
    if uses_hook(c.get("body")):
        if not (isinstance(body.get("hook"), dict) and "scheme" in body["hook"]) or "keep" not in c:
            return "call hook"
    return ""


def _calls_why(body: dict) -> str:
    calls = body["calls"]
    if not isinstance(calls, dict) or not 1 <= len(calls) <= 64:
        return "calls"
    for name, c in calls.items():
        why = _call_head_why(name, c) or _call_flags_why(c) or _call_fixed_why(c) or _call_limits_why(c) \
            or _call_shape_why(c, body) or _bytes_fields(c, calls)
        if why:
            return why
    return ""


def _signed_in_why(a) -> str:
    if not isinstance(a, dict) or not {"field", "value"} <= set(a) or not set(a) <= {"call", "field", "value"} \
            or not (isinstance(a["field"], str) and _KPATH.fullmatch(a["field"])) \
            or ("call" in a and not _call_name(a["call"])) \
            or not (isinstance(a["value"], str) and 1 <= len(a["value"]) <= 320):
        return "sign_in signed_in"
    return ""


def _sign_key_why(k) -> str:
    if not isinstance(k, dict) or not {"call", "field"} <= set(k) or not set(k) <= {"call", "field", "account"} \
            or not _call_name(k["call"]) \
            or not all(isinstance(v, str) and _KPATH.fullmatch(v) for f, v in k.items() if f != "call"):
        return "sign_in key"
    return ""


def _own_key(k) -> bool:
    """a key the person made at the service: {call, account, refused?, says}. Never beside `signed_in`, which it could not answer"""
    if not isinstance(k, dict) or not {"call", "account", "says"} <= set(k) or not set(k) <= {"call", "account", "refused", "says"}:
        return False
    return _call_name(k["call"]) and isinstance(k["says"], str) and 1 <= len(k["says"]) <= 400 \
        and _keep([k["account"]]) and ("refused" not in k or _keep(k["refused"]) and len(k["refused"]) <= 8)


def _sign_in_why(body: dict) -> str:
    if "sign_in" in body:
        s = body["sign_in"]
        if not isinstance(s, dict) or not set(s) <= {"authorize", "signed_in", "key", "own_key"}:
            return "sign_in"
        if "own_key" in s and ("signed_in" in s or not _own_key(s["own_key"])):
            return "sign_in own_key"
        if s.get("authorize") not in SIGN_IN_AT:
            return "sign_in authorize"
        if "signed_in" in s:
            return _signed_in_why(s["signed_in"]) or (_sign_key_why(s["key"]) if "key" in s else "")
        if "key" in s:
            return _sign_key_why(s["key"])
    return ""


def fits(body) -> str:
    """'' when body is a broker.v1 `connection` (the same rules as broker.schema.json#/$defs/connection), else what is wrong, in
    fixed words. Hand-written like the core's own checker (core/api/automations.py): the image carries no schema library."""
    why = _top_why(body) or _credential_why(body) or _header_days_why(body) or _calls_why(body) or _sign_in_why(body)
    if why:
        return why
    if "hook" in body and not _hook_block(body["hook"]):
        return "hook"
    return _hook_stop_why(body) if "hook" in body else ""


class Connections(Core):
    """The vouched Connections that fit broker.v1, by name, as last read. `get(name)` is what every door uses."""

    def __init__(self, base: str, token_file: str, transport: Optional[httpx.BaseTransport] = None):
        super().__init__(base, token_file, transport)
        self._by_name: dict[str, dict] = {}
        self._node_of: dict[str, str] = {}
        self._lock = threading.Lock()
        self.read_once = False
        self._ids_read: Optional[list] = None
        self.clock = time.monotonic
        self._ok_at: Optional[float] = None     # when the last good read was done (None: not read yet)
        self._failed = False                    # the last read failed: nothing declared is current until one succeeds
        self._reread = threading.Lock()
        self._tried_at: Optional[float] = None

    def _fresh(self) -> bool:
        with self._lock:
            return self._ok_at is not None and not self._failed and self.clock() - self._ok_at <= FRESH

    def current(self) -> bool:
        """True when what the brain declares may be used now: the last read succeeded and is at most FRESH s old. Else the brain is read
        again now (at most once per REREAD s), and True only when that read succeeds. A brain that cannot be read: False, so every
        call and hook fact that depends on a declaration waits (fail closed)."""
        if self._fresh():
            return True
        with self._reread:
            if self._fresh():
                return True
            now = self.clock()
            if self._tried_at is not None and now - self._tried_at < REREAD:
                return False
            self._tried_at = now
            self.refresh()
        return self._fresh()

    def declared(self, name) -> Optional[dict]:
        """`get(name)` while the declaration is current (`current`), else None"""
        return self.get(name) if self.current() else None

    def get(self, name) -> Optional[dict]:
        with self._lock:
            c = self._by_name.get(name)
        return c if c is not None and pinned(c) == "" else None   # the pin again, on every use

    def oauth(self, provider, clients: dict):
        """(body, '') for the one running node whose `credential.provider` is this store name (pinned, as `get` answers it) and whose
        `oauth2` is within its client's allow-list (`held`); else (None or the body, what is wrong, in fixed words)"""
        found = [c for c in (self.get(n) for n in self.names()) if c is not None and (c.get("credential") or {}).get("provider") == provider]
        if len(found) != 1:
            return None, "no node" if not found else "two nodes, one provider"
        return found[0], held(found[0], clients)

    def node_of(self, name) -> Optional[str]:
        """the id of the Connection node the broker read under that name (where its hook facts are written)"""
        with self._lock:
            return self._node_of.get(name)

    def vouched_body(self, nid: str) -> Optional[dict]:
        """the body of node nid, read now from the core as the broker itself; None when the broker may not see it or the operator does not
        vouch for its current revision; Failed when the core does not answer"""
        node = self._node(nid)
        return body_of(node) if node.get("id") == nid and node.get("vouched") is True and not node.get("ended") else None

    def _node(self, nid: str) -> dict:
        """a Node without its Facts; {} when there is none"""
        return self.object_at("/v1/node/" + nid, {"facts_limit": 1, "links_limit": 1}) or {}

    def names(self) -> list:
        with self._lock:
            return sorted(self._by_name)

    def _ids(self) -> list:
        """the ids of all it may use; the brain tells them in one answer, and with them the limits its Keepers set"""
        told = self.object_at("/v1/walk", {"kind": "see", "dir": "out"}) or {}
        limits.hear(told.get("limits"))
        return [x.get("id") for x in told.get("results") or [] if isinstance(x, dict)]

    def read(self) -> dict:
        """{name: body} of every vouched Connection that fits broker.v1 and its pin; Failed when the core does not answer (the last read stays).
        The node ids are kept in self._read_nodes for refresh."""
        self._ids_read = ids = self._ids()
        out, seen, skipped = {}, {}, []  # type: ignore[var-annotated]  # untyped accumulators
        for nid in ids:
            if not isinstance(nid, str) or not _UUID.fullmatch(nid):
                continue
            node = self._node(nid)
            body = body_of(node)
            if body is None or body.get("kind") != "Connection":
                continue                                 # it ended since the list was read
            why = "not vouched" if node.get("vouched") is not True and not body_pinned(body) else (fits(body) or pinned(body))
            if why:
                skipped.append({"node": nid, "name": body.get("name") if isinstance(body.get("name"), str) else "", "why": why})
                continue
            seen.setdefault(body["name"], []).append(nid)
            out[body["name"]] = body
        for name, nodes in seen.items():
            if len(nodes) > 1:
                out.pop(name, None)
                skipped.append({"node": ",".join(nodes), "name": name, "why": "two nodes, one name"})
        self._read_nodes = {name: nodes[0] for name, nodes in seen.items() if name in out}
        for s in skipped:
            log_event("connection_not_run", level="warning", fields=s)
        return out

    def look(self) -> None:
        """what the Keepers set, heard anew; and when the list is another than the one that was read, all of it is read at once. A brain that does not
        answer changes nothing here: `refresh` finds that out"""
        try:
            ids = self._ids()
        except Failed:
            return
        if ids != self._ids_read:
            self.refresh()

    def refresh(self) -> list:
        try:
            got = self.read()
        except Failed:
            with self._lock:
                self._failed = True
            log_event("connections_read_failed", level="warning", fields={})
            return self.names()
        with self._lock:
            self._by_name, self._node_of, self.read_once = got, dict(getattr(self, "_read_nodes", {})), True
            self._ok_at, self._failed = self.clock(), False
        return sorted(got)
