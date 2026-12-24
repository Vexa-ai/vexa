"""`POST /held/list`, `/held/secret`, `/held/state` (a generic service; contract held-connections.v1).

A kept item is one secret kept for its owner: `{owner, kind, provider, grant}` beside an opaque JSON `secret`, in the store
(`held-<id>`; `if_version` is the store's cas), and its state apart (`held-state-<id>`), so a state change never moves the secret's
number. Nothing here is written for one kind or one caller.

The wire is the request door's: the exact body bytes signed with Ed25519 (`Brain-Signature: ed25519=<base64>`), `sent_at` within
60 s, a signature seen once. The signer is the body's `caller`, a name in VEXA_HELD_CALLERS_FILE (held_callers.v1: each
caller's PUBLIC key and the automation id its Grants name); the core cannot sign here and a caller cannot sign for another.

A secret is read or written, and a state set, only when BOTH locks pass:
1. the item's kind has a hand-out pin naming the caller (`hand_out_to`), in the pin file or in the signed list where a deployment
   follows one: only whoever ships the file or signs the list adds a kind or a caller;
2. the body's Grant, read from the core on every call, was written by the owner for themself, names this item, the caller's
   automation and the call `hand_out`, has not expired (at most 365 days), and no `grant` fact ended it.
`list` answers ids, kind, provider, state, number and the Grant to name: never a secret.

Answers: 401 a bad signature, 400 not a held call, 409 {status: refused, reason}, 503 {status: failed, reason, retry_after}. Every
reason is a fixed word; no log line, error or answer carries a secret but the `secret` of a read.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets as _secrets
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, List, Optional

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ..connections import grants as gr
from ..door import pq_sig
from ..connections.catalog import hand_out_to, ticket_pin
from ..obs import log_event
from ..store import StoreUnavailable

PREFIX = "/held"
PATHS = {"list": PREFIX + "/list", "secret": PREFIX + "/secret", "state": PREFIX + "/state",
         "ticket": PREFIX + "/ticket", "redeem": PREFIX + "/redeem"}
MAX_BODY = {"list": 16 * 1024, "secret": 1024 * 1024, "state": 16 * 1024, "ticket": 16 * 1024, "redeem": 1024 * 1024}
SKEW = 60
CALL = "hand_out"                       # the call a hand-out Grant names
TICKET_CALL = "ticket"                  # the call a Grant names to let its caller ask tickets: in effect a hand-out to that caller
TICKET_MIN, TICKET_MAX = 60, 12 * 3600  # a ticket lives 1 min to 12 h: a meeting's length plus its margin
TICKETS = "held-tickets"                # {"tickets": [sha256, ...]}: the follower drops the expired ones
TICKETS_MAX = 4096                      # live tickets in all: past it a mint is refused (tickets_full) until the sweep drops some
TICKETS_PER_ITEM = 8                    # live tickets of one item, each for its own launch: past it, tickets_full
TICKET_READS, TICKET_WRITES = 1, 1      # one read of the secret and one write back per ticket; state any number of times
_TICKET = re.compile(r"[A-Za-z0-9_-]{43}")
STATES = ("ok", "expired", "refused", "off")
MAX_LIST = 200
OWNERS = "held-owners"                  # {"owners": [owner, ...]}: whose items the follower walks
CAS_TRIES = 8
CALLERS = "held_callers.v1"
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_NAME = re.compile(r"[a-z0-9][a-z0-9_.-]{0,63}")
_REQ = re.compile(r"[a-z0-9][a-z0-9:_.-]{0,63}")    # a requester: an opaque id the caller names; the Grant's `for` lists them
MAX_FOR = 500
_TIME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})")
COMMON = {"v", "call_id", "caller", "sent_at"}
KEYS = {
    "list": COMMON | {"requester"},
    "read": COMMON | {"op", "connection", "grant", "requester"},
    "write": COMMON | {"op", "connection", "grant", "requester", "if_version", "secret", "kind", "provider"},
    "state": COMMON | {"connection", "grant", "requester", "state"},
    "ticket": COMMON | {"connection", "grant", "requester", "launch", "redeemer", "ttl"},
}
NEED = {"list": KEYS["list"], "read": KEYS["read"], "write": KEYS["write"] - {"kind", "provider"}, "state": KEYS["state"],
        "ticket": KEYS["ticket"]}
#: a redeem is not signed: the ticket is its only credential, bound to one launch (the redeemer holds no standing key)
REDEEM = {"read": {"v", "ticket", "launch", "op"}, "write": {"v", "ticket", "launch", "op", "if_version", "secret"},
          "state": {"v", "ticket", "launch", "op", "state"}}


def record_path(cid: str) -> str:
    return "held-" + cid


def state_path(cid: str) -> str:
    return "held-state-" + cid


def index_path(owner: str) -> str:
    return "held-index-" + owner


def ticket_path(digest: str) -> str:
    return "held-ticket-" + digest


def item_tickets_path(cid: str) -> str:
    return "held-item-tickets-" + cid


def ticket_digest(ticket: str) -> str:
    """Only this is kept: the ticket itself is answered once and never stored or logged."""
    return hashlib.sha256(ticket.encode("ascii")).hexdigest()


def _caller(name, c, autos: set) -> dict:
    from cryptography.hazmat.primitives import serialization  # noqa: PLC0415
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey  # noqa: PLC0415

    if not (isinstance(name, str) and _NAME.fullmatch(name) and isinstance(c, dict) and {"key", "automation"} <= set(c) <= {"key", "automation", "pq_key"}
            and isinstance(c["key"], str) and "PRIVATE" not in c["key"]
            and isinstance(c["automation"], str) and _UUID.fullmatch(c["automation"])):
        raise ValueError("VEXA_HELD_CALLERS_FILE: bad caller " + repr(name))
    if c["automation"] in autos:                    # one automation per caller: a Grant names exactly one
        raise ValueError("VEXA_HELD_CALLERS_FILE: two callers share an automation id")
    autos.add(c["automation"])
    try:
        key = serialization.load_pem_public_key(c["key"].encode("ascii"))
    except (ValueError, UnicodeEncodeError):
        raise ValueError("VEXA_HELD_CALLERS_FILE: bad key for " + repr(name)) from None
    if not isinstance(key, Ed25519PublicKey):
        raise ValueError("VEXA_HELD_CALLERS_FILE: not an Ed25519 key for " + repr(name))
    try:
        pq = pq_sig.load_keys(c["pq_key"]) if "pq_key" in c else []
    except (ValueError, TypeError, AttributeError):
        raise ValueError("VEXA_HELD_CALLERS_FILE: bad pq_key for " + repr(name)) from None
    return {"key": key, "automation": c["automation"], "pq": pq}


def load_callers(path) -> dict:
    """{name: {"key": Ed25519PublicKey, "automation": uuid, "pq": [ML-DSA-65 keys]}} from the callers file (`pq_key`: optional PEM text,
    one or more keys, for Brain-Signature-PQ); ValueError (the boot stops) otherwise. A private
    key in the file refuses the boot: this side verifies and cannot sign."""
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError("VEXA_HELD_CALLERS_FILE: not a readable " + CALLERS) from None
    callers = d.get("callers") if isinstance(d, dict) and d.get("contract") == CALLERS else None
    if not isinstance(callers, dict) or not callers or len(callers) > 32:
        raise ValueError("VEXA_HELD_CALLERS_FILE: not " + CALLERS)
    out = {}
    autos: set[str] = set()
    for name, c in callers.items():
        out[name] = _caller(name, c, autos)
    return out


def _check_expiry(grant: dict, body: dict, now) -> None:
    try:
        written, expires = gr.parse_time(grant.get("at")), gr.parse_time(body.get("expires"))
    except (ValueError, TypeError):
        raise gr.Refused("grant_expired") from None
    if expires > written + timedelta(days=gr.MAX_DAYS) or now() >= expires:
        raise gr.Refused("grant_expired")


def verb_of(path: str, s) -> str:
    if path == PATHS["list"]:
        return "list"
    if path == PATHS["state"]:
        return "state"
    if path == PATHS["ticket"]:
        return "ticket"
    return s.get("op") if isinstance(s, dict) and s.get("op") in ("read", "write") else ""  # type: ignore[return-value]  # "read" or "write" here


def _write_ok(s: dict) -> bool:
    v = s["if_version"]
    if isinstance(v, bool) or not isinstance(v, int) or v < 0 or not isinstance(s["secret"], dict):
        return False
    made = {"kind", "provider"} & set(s)
    if (v == 0) != (made == {"kind", "provider"}) or (v != 0 and made):
        return False
    return not (v == 0 and not all(isinstance(s[k], str) and _NAME.fullmatch(s[k]) for k in ("kind", "provider")))


def _tail_ok(verb: str, s: dict) -> bool:
    ids = () if verb == "list" else ("connection", "grant")
    if not all(isinstance(s[k], str) and _UUID.fullmatch(s[k]) for k in ids):
        return False
    if not (isinstance(s["requester"], str) and _REQ.fullmatch(s["requester"])):
        return False
    if verb == "state" and s["state"] not in STATES:
        return False
    if verb == "ticket":
        ttl = s["ttl"]
        return (isinstance(s["launch"], str) and bool(_REQ.fullmatch(s["launch"])) and isinstance(s["redeemer"], str)
                and bool(_NAME.fullmatch(s["redeemer"])) and not isinstance(ttl, bool) and isinstance(ttl, int)
                and TICKET_MIN <= ttl <= TICKET_MAX)
    return verb != "write" or _write_ok(s)


def shape(verb: str, s) -> str:
    """'' when s is a held call of this verb."""
    if verb not in KEYS or not isinstance(s, dict) or not NEED[verb] <= set(s) or not set(s) <= KEYS[verb] or s.get("v") != 1:
        return "bad_held"
    if not (isinstance(s["call_id"], str) and _UUID.fullmatch(s["call_id"]) and isinstance(s["caller"], str)
            and _NAME.fullmatch(s["caller"]) and isinstance(s["sent_at"], str) and _TIME.fullmatch(s["sent_at"])):
        return "bad_held"
    if not _tail_ok(verb, s):
        return "bad_held"
    return ""


def redeem_shape(s) -> str:
    """'' when s is a redeem body: {v, ticket, launch, op} and the op's own fields, closed."""
    op = s.get("op") if isinstance(s, dict) else None
    if op not in REDEEM or set(s) != REDEEM[op] or s.get("v") != 1:
        return "bad_held"
    if not (isinstance(s["ticket"], str) and _TICKET.fullmatch(s["ticket"]) and isinstance(s["launch"], str) and _REQ.fullmatch(s["launch"])):
        return "bad_held"
    if op == "write":
        v = s["if_version"]
        if isinstance(v, bool) or not isinstance(v, int) or v < 1 or not isinstance(s["secret"], dict):
            return "bad_held"
    if op == "state" and s["state"] not in STATES:
        return "bad_held"
    return ""


def _refused(reason: str):
    return JSONResponse({"status": "refused", "reason": reason}, 409, headers={"Cache-Control": "no-store"})


def _failed(reason: str, after: int):
    return JSONResponse({"status": "failed", "reason": reason, "retry_after": after}, 503, headers={"Cache-Control": "no-store"})


def _ok(body: dict):
    return JSONResponse(body, 200, headers={"Cache-Control": "no-store"})


class HeldDoor:
    """The three verbs over the store, the core's Grants (the request door's GrantSource) and a fact writer."""

    def __init__(self, b, *, callers: dict, grants, writer, pins: Optional[dict] = None,
                 now: Callable[[], datetime] = lambda: datetime.now(timezone.utc), pq_mode: str = "off"):
        self.pq_mode = pq_mode
        self.b, self.callers, self.grants, self.writer, self.pins, self.now = b, callers, grants, writer, pins, now
        self._lock = threading.Lock()
        self._items: dict[str, threading.Lock] = {}     # one lock per item: the verbs and the follower never interleave on it
        self._seen: dict[str, float] = {}

    # ---- the wire ------------------------------------------------------------------------------------------------------
    def verify(self, raw: bytes, header: str, pq: str = "") -> dict:
        from cryptography.exceptions import InvalidSignature  # noqa: PLC0415

        if not header.startswith("ed25519="):
            raise PermissionError
        sig = header[8:]
        try:
            decoded = base64.b64decode(sig + "=" * (-len(sig) % 4), altchars=b"-_", validate=True)
        except (ValueError, TypeError):
            raise PermissionError from None
        signer = None                                    # the signature first, over the raw bytes; nothing is parsed before it
        for name, c in self.callers.items():
            try:
                c["key"].verify(decoded, raw)
            except (InvalidSignature, ValueError, TypeError):
                continue
            signer = name
            break
        if signer is None:
            raise PermissionError
        keys = self.callers[signer].get("pq", ())
        pq_sig.check(self.pq_mode, raw, pq, keys)      # an enrolled caller sends the PQ half in accept mode too (pq_sig.check)
        try:
            s = json.loads(raw, parse_constant=gr_no_constant)
        except (ValueError, TypeError, RecursionError):
            raise PermissionError from None
        if not isinstance(s, dict) or s.get("caller") != signer:     # the body names the key that signed it
            raise PermissionError
        if not isinstance(s.get("sent_at"), str) or not _TIME.fullmatch(s["sent_at"]):
            raise PermissionError
        try:
            t = datetime.fromisoformat(s["sent_at"].replace("Z", "+00:00"))
        except ValueError:
            raise PermissionError from None
        if t.tzinfo is None or abs((self.now() - t).total_seconds()) > SKEW:
            raise PermissionError
        seen, mono = hashlib.sha256(decoded).hexdigest(), time.monotonic()
        with self._lock:
            for k in [k for k, v in self._seen.items() if mono - v > 2 * SKEW]:
                del self._seen[k]
            if seen in self._seen:
                raise PermissionError
            self._seen[seen] = mono
        return s

    def item(self, cid: str) -> threading.Lock:
        with self._lock:
            return self._items.setdefault(cid, threading.Lock())

    def alive(self, grant, states) -> bool:
        """What the follower checks: a Grant that still exists, is not ended, has not expired and lives at most 365 days (as granted())."""
        body = grant.get("body") if isinstance(grant, dict) else None
        if not isinstance(body, dict) or gr.ended(states):
            return False
        try:
            written, expires = gr.parse_time(grant.get("at")), gr.parse_time(body.get("expires"))
        except (ValueError, TypeError):
            return False
        return expires <= written + timedelta(days=gr.MAX_DAYS) and self.now() < expires

    # ---- the two locks -------------------------------------------------------------------------------------------------
    def pinned(self, kind, caller: str) -> None:
        to = hand_out_to(kind, self.pins)
        if not to:
            raise gr.Refused("kind_not_pinned")
        if caller not in to:
            raise gr.Refused("caller_not_pinned")

    def granted(self, gid: str, cid: str, caller: str, requester: str, call: str = CALL) -> tuple:
        """(the owner, the Grant's `for`) when the Grant opens a hand-out of this item to this caller for this requester; Refused
        otherwise. A hand-out Grant is a call Grant plus `for`: the requesters it is open to (1 to 500 opaque ids)."""
        grant, states = self.grants.fetch(gid)
        if grant is None:
            raise gr.Refused("grant_missing")
        body: Any = grant.get("body") if isinstance(grant, dict) else None
        person = body.get("person") if isinstance(body, dict) else None
        if not (isinstance(person, str) and _UUID.fullmatch(person)):
            raise gr.Refused("grant_mismatch")
        rest = {k: v for k, v in body.items() if k != "for"}
        gr.grant_body(dict(grant, body=rest), gid=gid, person=person)   # a call Grant: by its person for themself, an automation id
        whom = body.get("for")
        if not (isinstance(whom, list) and 0 < len(whom) <= MAX_FOR
                and all(isinstance(w, str) and _REQ.fullmatch(w) for w in whom)):
            raise gr.Refused("grant_mismatch")                         # no `for`: open to nobody
        if body.get("connection") != cid:
            raise gr.Refused("grant_mismatch")
        if body.get("automation") != self.callers[caller]["automation"]:
            raise gr.Refused("grant_caller")
        calls = body.get("calls")
        if not isinstance(calls, list) or call not in calls:
            raise gr.Refused("grant_call")
        _check_expiry(grant, body, self.now)
        if gr.ended(states):
            raise gr.Refused("grant_inactive")
        if requester not in whom:
            raise gr.Refused("grant_requester")
        return person, sorted(set(whom))

    def held(self, cid: str):
        rec = self.b.store.get(record_path(cid))
        if rec is None or not isinstance(rec.data, dict):
            raise gr.Refused("unknown_connection")
        return rec

    def side(self, cid: str) -> dict:
        """The item's state record: {state, grant} (grant: the Grant last used on it; the follower follows it)."""
        rec = self.b.store.get(state_path(cid))
        return dict(rec.data) if rec is not None and isinstance(rec.data, dict) else {}

    def state_of(self, cid: str) -> str:
        st = self.side(cid).get("state")
        return st if st in STATES else "ok"

    def follow(self, cid: str, gid: str, whom: list, state: Optional[str] = None) -> None:
        """Record the Grant, its `for` (what list filters on) and a state on the side record when one changed; nothing otherwise."""
        cur = self.side(cid)
        new = dict(cur, grant=gid, **{"for": whom}, **({"state": state} if state else {}))
        if new != cur:
            self.b.store.put(state_path(cid), new)

    def _cas_add(self, path: str, field: str, value: str) -> None:
        """Add value to the list `field` of the record at path, by cas (two replicas never lose an entry)."""
        for _ in range(CAS_TRIES):
            rec = self.b.store.get(path)
            have = list(rec.data.get(field) or []) if rec is not None and isinstance(rec.data, dict) else []
            if value in have:
                return
            try:
                self.b.store.put(path, {field: have + [value]}, cas=rec.version if rec is not None else 0)
                return
            except StoreUnavailable as e:
                if e.kind != "conflict":
                    raise
        raise gr.Failed("store_busy", 5)

    def _cas_drop(self, path: str, field: str, value: str) -> None:
        for _ in range(CAS_TRIES):
            rec = self.b.store.get(path)
            have = list(rec.data.get(field) or []) if rec is not None and isinstance(rec.data, dict) else []
            if value not in have:
                return
            try:
                self.b.store.put(path, {field: [x for x in have if x != value]}, cas=rec.version)
                return
            except StoreUnavailable as e:
                if e.kind != "conflict":
                    raise
        raise gr.Failed("store_busy", 5)

    def owned(self, owner: str) -> list:
        rec = self.b.store.get(index_path(owner))
        ids = rec.data.get("held") if rec is not None and isinstance(rec.data, dict) else None
        return [c for c in ids if isinstance(c, str)] if isinstance(ids, list) else []

    def locked(self, s: dict):
        """The item's record once both locks pass for this caller and its Grant names this owner."""
        rec = self.held(s["connection"])
        self.pinned(rec.data.get("kind"), s["caller"])
        owner, whom = self.granted(s["grant"], s["connection"], s["caller"], s["requester"])
        if owner != rec.data.get("owner"):
            raise gr.Refused("owner_mismatch")
        return rec, whom

    # ---- the verbs -----------------------------------------------------------------------------------------------------
    def list(self, s: dict) -> dict:
        """Every item pinned to the caller whose Grant lists the requester, from any owner: the side records' `for` choose the
        candidates (store reads only), and each candidate's Grant is checked live."""
        out: list[dict] = []
        for owner in self.owners():
            for cid in self.owned(owner):
                if len(out) >= MAX_LIST:
                    return {"connections": out}
                side = self.side(cid)
                if s["requester"] not in (side.get("for") or []):
                    continue
                rec = self.b.store.get(record_path(cid))
                if rec is None or not isinstance(rec.data, dict) or rec.data.get("owner") != owner:
                    continue                              # an index entry whose write did not land: skipped
                gid: Any = side.get("grant") or rec.data.get("grant")
                try:
                    self.pinned(rec.data.get("kind"), s["caller"])
                    if self.granted(gid, cid, s["caller"], s["requester"])[0] != owner:
                        continue
                except gr.Refused:
                    continue
                st = side.get("state")
                out.append({"id": cid, "kind": rec.data["kind"], "provider": rec.data.get("provider"),
                            "state": st if st in STATES else "ok", "version": rec.version, "grant": gid})
        return {"connections": out}

    def owners(self) -> List[str]:
        rec = self.b.store.get(OWNERS)
        owners = rec.data.get("owners") if rec is not None and isinstance(rec.data, dict) else None
        return [o for o in owners if isinstance(o, str)] if isinstance(owners, list) else []

    def read(self, s: dict) -> dict:
        cid = s["connection"]
        with self.item(cid):
            return self._read(s)

    def _read(self, s: dict) -> dict:
        rec, whom = self.locked(s)
        self.follow(s["connection"], s["grant"], whom)
        return {"connection": s["connection"], "version": rec.version, "state": self.state_of(s["connection"]),
                "secret": rec.data.get("secret")}

    def write(self, s: dict) -> dict:
        cid = s["connection"]
        with self.item(cid):
            return self._write(s)

    def _write(self, s: dict) -> dict:
        cid, want = s["connection"], s["if_version"]
        if want == 0:
            self.pinned(s["kind"], s["caller"])              # both locks before anything about the item is answered
            owner, whom = self.granted(s["grant"], cid, s["caller"], s["requester"])
            if self.b.store.get(record_path(cid)) is not None:
                raise gr.Refused("connection_exists")
            data = {"owner": owner, "kind": s["kind"], "provider": s["provider"]}
            self._cas_add(OWNERS, "owners", owner)            # the indexes first: a record is never left out of them
            self._cas_add(index_path(owner), "held", cid)
        else:
            rec, whom = self.locked(s)
            if rec.version != want:
                raise gr.Refused("version_conflict")
            data = {k: rec.data.get(k) for k in ("owner", "kind", "provider")}
        try:
            out = self.b.store.put(record_path(cid), dict(data, grant=s["grant"], secret=s["secret"]), cas=want)
        except StoreUnavailable as e:
            if e.kind == "conflict":
                raise gr.Refused("connection_exists" if want == 0 else "version_conflict") from None
            raise
        if want == 0:
            self._cas_add(index_path(data["owner"]), "held", cid)    # again, once the record landed: a pass may have dropped it
        self.follow(cid, s["grant"], whom)
        return {"connection": cid, "version": out.version}

    def state(self, s: dict) -> dict:
        cid = s["connection"]
        with self.item(cid):
            return self._state(s)

    def _state(self, s: dict) -> dict:
        rec, whom = self.locked(s)
        if self.side(s["connection"]).get("state") != s["state"]:      # a repeat writes nothing; the fact first, then the store
            self.writer.add_fact(s["grant"], {"kind": "held_state", "connection": s["connection"], "state": s["state"]},
                                 "held:" + PATHS["state"])
        self.follow(s["connection"], s["grant"], whom, s["state"])
        return {"connection": s["connection"], "state": s["state"], "version": rec.version}

    # ---- tickets (held-connections.v1 § ticket) ---------------------------------------------------------------------
    def ticket(self, s: dict) -> dict:
        """A single-use ticket for one launch, answered to the caller (pinned in ticket_by). The ticket is a bearer credential and
        redeem is unsigned, so whoever holds it, the caller included, can read the secret once and write it back once: a ticket
        Grant is in effect a hand-out to that caller, bounded to one live ticket per launch and TICKETS_PER_ITEM per item. What it
        buys is that the redeemer (pinned in ticket_for) holds no standing key: one compromised bot opens one launch's item, once.
        Both locks, and the item's state, are checked here and again at every redeem: a Grant ended in between ends the ticket."""
        cid = s["connection"]
        with self.item(cid):
            rec = self.held(cid)
            by, to = ticket_pin(rec.data.get("kind"), self.pins)
            if s["caller"] not in by:
                raise gr.Refused("caller_not_pinned")
            if s["redeemer"] not in to:
                raise gr.Refused("redeemer_not_pinned")
            owner, whom = self.granted(s["grant"], cid, s["caller"], s["requester"], TICKET_CALL)
            if owner != rec.data.get("owner"):
                raise gr.Refused("owner_mismatch")
            if self.state_of(cid) in ("off", "refused"):
                raise gr.Refused("connection_" + self.state_of(cid))
            live = self._live_tickets(cid)
            if any(d.get("launch") == s["launch"] for d in live.values()):
                raise gr.Refused("ticket_launch_taken")
            if len(live) >= TICKETS_PER_ITEM or len(self._index(TICKETS, "tickets")) >= TICKETS_MAX:
                raise gr.Refused("tickets_full")
            ticket = _secrets.token_urlsafe(32)
            digest = ticket_digest(ticket)
            expires = self.now() + timedelta(seconds=s["ttl"])
            self._cas_add(TICKETS, "tickets", digest)              # the indexes first: an expired ticket is never left behind
            self._cas_add(item_tickets_path(cid), "tickets", digest)
            self.b.store.put(ticket_path(digest), {"connection": cid, "grant": s["grant"], "requester": s["requester"],
                                                   "caller": s["caller"], "redeemer": s["redeemer"], "launch": s["launch"],
                                                   "expires": expires.isoformat(), "reads": TICKET_READS,
                                                   "writes": TICKET_WRITES}, cas=0)
            self.follow(cid, s["grant"], whom)
        return {"connection": cid, "ticket": ticket, "expires": expires.isoformat()}

    def _index(self, path: str, field: str) -> List[str]:
        rec = self.b.store.get(path)
        have = rec.data.get(field) if rec is not None and isinstance(rec.data, dict) else None
        return [d for d in have if isinstance(d, str)] if isinstance(have, list) else []

    def _live_tickets(self, cid: str) -> dict:
        """{digest: ticket record} of the item's tickets not yet expired (at most TICKETS_PER_ITEM reads). A digest whose record
        is gone or expired leaves the item's index here, so the index never grows stale (the sweep drops the global entry)."""
        out = {}
        for digest in self._index(item_tickets_path(cid), "tickets"):
            t = self.b.store.get(ticket_path(digest))
            try:
                live = t is not None and isinstance(t.data, dict) and self.now() < gr.parse_time(t.data.get("expires"))
            except (ValueError, TypeError):
                live = False
            if live:
                out[digest] = t.data
            else:
                self._cas_drop(item_tickets_path(cid), "tickets", digest)
        return out

    def _ticket_of(self, s: dict):
        """(the ticket's store record, the item's record) when the ticket is live for this launch and both locks still pass."""
        t = self.b.store.get(ticket_path(ticket_digest(s["ticket"])))
        if t is None or not isinstance(t.data, dict):
            raise gr.Refused("ticket_unknown")
        d = t.data
        try:
            expired = self.now() >= gr.parse_time(d.get("expires"))
        except (ValueError, TypeError):
            expired = True
        if expired:
            raise gr.Refused("ticket_expired")
        if d.get("launch") != s["launch"]:
            raise gr.Refused("ticket_launch")
        rec = self.held(d["connection"])
        by, to = ticket_pin(rec.data.get("kind"), self.pins)
        if d.get("caller") not in by or d.get("redeemer") not in to or d.get("caller") not in self.callers:
            raise gr.Refused("ticket_unpinned")
        owner, _ = self.granted(d["grant"], d["connection"], d["caller"], d["requester"], TICKET_CALL)
        if owner != rec.data.get("owner"):
            raise gr.Refused("owner_mismatch")
        if self.state_of(d["connection"]) in ("off", "refused"):     # switched off or refused after the mint: the ticket is dead
            raise gr.Refused("connection_" + self.state_of(d["connection"]))
        return t, rec

    def _spend(self, t, path: str, field: str) -> None:
        """Take one use of `field` off the ticket by cas: two redeems of the last use never both pass, on any replica."""
        if int(t.data.get(field) or 0) < 1:
            raise gr.Refused("ticket_used")
        try:
            self.b.store.put(path, dict(t.data, **{field: int(t.data[field]) - 1}), cas=t.version)
        except StoreUnavailable as e:
            if e.kind == "conflict":
                raise gr.Refused("ticket_used") from None
            raise

    def redeem(self, s: dict) -> dict:
        digest = ticket_digest(s["ticket"])
        t = self.b.store.get(ticket_path(digest))
        cid = t.data.get("connection") if t is not None and isinstance(t.data, dict) else None
        if not isinstance(cid, str):
            raise gr.Refused("ticket_unknown")
        with self.item(cid):
            t, rec = self._ticket_of(s)
            if s["op"] == "read":
                self._spend(t, ticket_path(digest), "reads")
                return {"connection": cid, "version": rec.version, "state": self.state_of(cid), "secret": rec.data.get("secret")}
            if s["op"] == "write":
                if rec.version != s["if_version"]:
                    raise gr.Refused("version_conflict")
                self._spend(t, ticket_path(digest), "writes")
                data = {k: rec.data.get(k) for k in ("owner", "kind", "provider", "grant")}
                try:
                    out = self.b.store.put(record_path(cid), dict(data, secret=s["secret"]), cas=s["if_version"])
                except StoreUnavailable as e:
                    if e.kind == "conflict":
                        raise gr.Refused("version_conflict") from None
                    raise
                return {"connection": cid, "version": out.version}
            if self.side(cid).get("state") != s["state"]:              # state: any number of times while the ticket lives
                self.writer.add_fact(t.data["grant"], {"kind": "held_state", "connection": cid, "state": s["state"]},
                                     "held:" + PATHS["redeem"])
                self.b.store.put(state_path(cid), dict(self.side(cid), state=s["state"]))
            return {"connection": cid, "state": s["state"], "version": rec.version}

    def sweep_tickets(self) -> int:
        """Drop every ticket past its expiry (record, then index entry). Returns how many."""
        rec = self.b.store.get(TICKETS)
        have = rec.data.get("tickets") if rec is not None and isinstance(rec.data, dict) else None
        n = 0
        for digest in [d for d in have if isinstance(d, str)] if isinstance(have, list) else []:
            t = self.b.store.get(ticket_path(digest))
            try:
                gone = t is None or not isinstance(t.data, dict) or self.now() >= gr.parse_time(t.data.get("expires"))
            except (ValueError, TypeError):
                gone = True
            if gone:
                if t is not None:
                    self.b.store.delete(ticket_path(digest))
                    cid = t.data.get("connection") if isinstance(t.data, dict) else None
                    if isinstance(cid, str):
                        self._cas_drop(item_tickets_path(cid), "tickets", digest)
                self._cas_drop(TICKETS, "tickets", digest)
                n += 1
        return n

    # ---- the follower ---------------------------------------------------------------------------------------------------
    def tick(self) -> int:
        """One pass: an item whose followed Grant is gone, ended or expired is erased (secret, state, index entry). A core that does
        not answer erases nothing. Returns how many were erased."""
        n = 0
        for owner in self.owners():
            for cid in self.owned(owner):
                item = self.b.store.get(record_path(cid))
                if item is None or not isinstance(item.data, dict):
                    with self.item(cid):                             # a create keeps this lock from its index add to its record
                        if self.b.store.get(record_path(cid)) is None:
                            self.b.store.delete(state_path(cid))
                            self._cas_drop(index_path(owner), "held", cid)
                    continue
                gid = self.side(cid).get("grant") or item.data.get("grant")
                seen = (gid, item.version)
                try:                                                 # the core read outside the item's lock: a call never waits on it
                    grant, states = self.grants.fetch(gid) if isinstance(gid, str) else (None, [])
                except gr.Failed:
                    continue
                with self.item(cid):
                    again = self.b.store.get(record_path(cid))
                    side = self.side(cid)
                    if again is None or (side.get("grant") or again.data.get("grant"), again.version) != seen:
                        continue                                     # a call changed it meanwhile: the next pass judges it
                    if self.alive(grant, states):
                        whom = grant["body"].get("for")              # the owner may have changed whom it lists: list follows
                        now_for = sorted({str(w) for w in whom}) if isinstance(whom, list) else None
                        if now_for is not None and side.get("grant") == gid and now_for != side.get("for"):
                            self.b.store.put(state_path(cid), dict(side, **{"for": now_for}))
                        continue
                    self.b.store.delete(state_path(cid))             # state first: a half-done erase leaves no orphan
                    self.b.store.delete(record_path(cid))
                    self._cas_drop(index_path(owner), "held", cid)
                log_event("held_erased", fields={"reason": "grant_ended"})
                n += 1
        return n

    def start(self, every: int = 60) -> threading.Thread:
        def loop():
            while True:
                time.sleep(every)
                try:
                    self.tick()
                    self.sweep_tickets()
                except Exception:  # noqa: BLE001 — the follower never dies; the next pass tries again
                    log_event("held_follow_fault", level="warning", fields={})
        t = threading.Thread(target=loop, name="held-follower", daemon=True)
        t.start()
        return t

    def handle_redeem(self, raw: bytes):
        try:
            s = json.loads(raw, parse_constant=gr_no_constant)
        except (ValueError, TypeError, RecursionError):
            s = None
        if redeem_shape(s):
            return JSONResponse({"detail": "Not a held call"}, 400, headers={"Cache-Control": "no-store"})
        verb = "redeem_" + s["op"]
        try:
            answer = self.redeem(s)
        except gr.Refused as e:
            log_event("held_answered", fields={"verb": verb, "status": "refused", "reason": e.reason})
            return _refused(e.reason)
        except gr.Failed as e:
            log_event("held_answered", fields={"verb": verb, "status": "failed", "reason": e.reason})
            return _failed(e.reason, max(1, min(int(e.retry_after), 3600)))
        except StoreUnavailable:
            log_event("held_answered", level="warning", fields={"verb": verb, "status": "failed", "reason": "store_unavailable"})
            return _failed("store_unavailable", 30)
        log_event("held_answered", fields={"verb": verb, "status": "ok"})
        return _ok(answer)



    def handle(self, path: str, raw: bytes, header: str, pq: str = ""):
        if path == PATHS["redeem"]:
            return self.handle_redeem(raw)
        try:
            s = self.verify(raw, header, pq)
        except PermissionError:
            log_event("held_refused", level="warning", fields={"kind": "signature"})
            return JSONResponse({"detail": "Signature refused"}, 401, headers={"Cache-Control": "no-store"})
        verb = verb_of(path, s)
        if shape(verb, s):
            return JSONResponse({"detail": "Not a held call"}, 400, headers={"Cache-Control": "no-store"})
        try:
            answer = getattr(self, verb)(s)
        except gr.Refused as e:
            log_event("held_answered", fields={"verb": verb, "status": "refused", "reason": e.reason})
            return _refused(e.reason)
        except gr.Failed as e:
            log_event("held_answered", fields={"verb": verb, "status": "failed", "reason": e.reason})
            return _failed(e.reason, max(1, min(int(e.retry_after), 3600)))
        except StoreUnavailable:
            log_event("held_answered", level="warning", fields={"verb": verb, "status": "failed", "reason": "store_unavailable"})
            return _failed("store_unavailable", 30)
        log_event("held_answered", fields={"verb": verb, "status": "ok"})
        return _ok(answer)


def gr_no_constant(name):
    raise ValueError("no NaN or Infinity")


def build(held: HeldDoor) -> APIRouter:
    router = APIRouter()

    def route(name: str):
        limit = MAX_BODY[name]

        async def held_route(request: Request):
            try:
                if int(request.headers.get("content-length") or 0) > limit:
                    return JSONResponse({"detail": "Body too large"}, 413, headers={"Cache-Control": "no-store"})
            except ValueError:
                return JSONResponse({"detail": "Bad length"}, 400, headers={"Cache-Control": "no-store"})
            raw = bytearray()
            async for chunk in request.stream():
                raw += chunk
                if len(raw) > limit:
                    return JSONResponse({"detail": "Body too large"}, 413, headers={"Cache-Control": "no-store"})
            from starlette.concurrency import run_in_threadpool  # noqa: PLC0415
            return await run_in_threadpool(held.handle, PATHS[name], bytes(raw), request.headers.get("brain-signature", ""),
                                            request.headers.get("brain-signature-pq", ""))
        held_route.__name__ = "held_" + name
        router.post(PATHS[name])(held_route)

    for name in PATHS:
        route(name)
    return router


def unconfigured() -> APIRouter:
    """No callers file: the three paths exist and answer 503."""
    router = APIRouter()

    def route(name: str):
        def held_route():
            return JSONResponse({"detail": "No held door configured"}, 503, headers={"Cache-Control": "no-store"})
        held_route.__name__ = "held_" + name
        router.post(PATHS[name])(held_route)

    for name in PATHS:
        route(name)
    return router


def from_env(door, env) -> Optional[HeldDoor]:
    """VEXA_HELD_CALLERS_FILE set: the held door over the request door's Grant source and fact writer (set without a request door,
    the boot stops). Unset: None, the three paths answer 503."""
    path = (env.get("VEXA_HELD_CALLERS_FILE") or "").strip()
    if not path:
        return None
    if door is None or getattr(door, "connect", None) is None:
        raise ValueError("VEXA_HELD_CALLERS_FILE is set but the request door is not")
    callers, mode = load_callers(path), getattr(door, "pq_mode", "off")      # the request door's, read once by settings.load
    if mode == "require" and not all(c["pq"] for c in callers.values()):
        raise ValueError("VEXA_PQ_MODE=require needs a pq_key for every caller in VEXA_HELD_CALLERS_FILE")
    return HeldDoor(door.b, callers=callers, grants=door.grants, writer=door.connect.writer, pq_mode=mode)
