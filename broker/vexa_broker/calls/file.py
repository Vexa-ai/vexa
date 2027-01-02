"""broker.v1 `POST /bytes`: a call a Connection declares with `answer: bytes`, its answer passed on as it arrives, under the owner's
Grant. Nothing here is written for one Connection or one kind of file.

1. the body is a broker.v1 `bytes` and its Ed25519 signature is the core's (as request.Door.verify: the exact bytes, `sent_at`
   within 60 s, a signature seen once);
2. the Connection is one the broker read (connections/catalog.py) and declares the call with `answer: bytes`; the caller's args are only
   the call's declared args that its `bind` does not `take` (a taken value is never the caller's);
3. the Grant and its states are read from the core and checked (grants.check, with no run_as: the core's connections door);
4. each `bind` is checked: its call is made with the same person's key and the args both calls declare, and the argument's value
   must be found at `at` in that answer; `take` fills the other args from the item that matched. Not found: refused, nothing sent.
   A bind that passed is kept BIND_SECONDS for (owner, connection, call, args), so the ranges of one play make one check;
5. the call is made with `range` passed as it is; the answer's status must be 200 or 206 and its content type one of `types`;
   its bytes are passed on as they arrive, at most `max_bytes` (counted while streaming). Past it, or when the service breaks off,
   the answer is cut: whoever reads it gets an error and no good ending.

Before any byte: 401 a bad signature, 400 not a broker.v1 bytes, 409 {status: refused, reason}, 503 {status: failed, reason,
retry_after}. It never answers a credential, an address or a header of the service but Content-Type, Content-Length,
Content-Range and Accept-Ranges; reasons are fixed words.
"""
from __future__ import annotations

import json
import re
import threading
import time
from typing import Optional

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from . import declared_call
from .request import open_shape
from ..connections.grants import Failed, Refused
from ..door import signed
from ..obs import log_event
from ..store import StoreUnavailable

PATH = "/bytes"
MAX_BODY = 16 * 1024                    # bytes of the question, never of the file
BIND_SECONDS = 30.0                     # a check of what was asked for counts so long: a player asks for one file in many pieces
BIND_MAX = 2000                         # checks remembered at once. Past it nothing is refused: each piece is checked anew
_RANGE = re.compile(r"bytes=[0-9]{1,12}-([0-9]{1,12})?")


def shape(s) -> str:
    """'' when s is a broker.v1 `bytes`: no argument of it is a list."""
    ok = open_shape(s, "bytes_id", "range") and not any(isinstance(v, list) for v in s["args"].values())
    return "" if ok and ("range" not in s or signed.each(_RANGE, s["range"])) else "bad_bytes"


def found(answer, at: str, value, take: dict) -> Optional[dict]:
    """The bind check: is `value` at the dotted path `at` of `answer` (a list searched item by item)? -> the `take` values, each read
    from the deepest item that matched and its path share, or None. Values compare as text, so 7 and "7" are one id."""
    parts, want = at.split("."), str(value)

    def walk(v, i, chain):
        if i == len(parts):
            return chain if (isinstance(v, (str, int)) and not isinstance(v, bool) and str(v) == want) else None
        if isinstance(v, list):
            for x in v:
                got = walk(x, i, chain + [(i, x)])
                if got is not None:
                    return got
            return None
        if not isinstance(v, dict) or parts[i] not in v:
            return None
        return walk(v[parts[i]], i + 1, chain)

    chain = walk(answer, 0, [])
    if chain is None:
        return None
    out = {}
    for arg, path in (take or {}).items():
        tp = path.split(".")
        n = 0                                               # the steps `at` and the path share
        while n < min(len(tp), len(parts)) and tp[n] == parts[n]:
            n += 1
        best = None                                          # the deepest list item inside the shared steps
        for i, x in chain:
            if i <= n:
                best = (i, x)
        v, rest = (best[1], tp[best[0]:]) if best else (answer, tp)
        for p in rest:
            v = v.get(p) if isinstance(v, dict) else None
        if isinstance(v, bool) or not isinstance(v, (str, int)) or str(v) == "":
            return None
        out[arg] = v
    return out


class BytesDoor:
    """Serves bytes calls over the request door's signature check, Grant source, kept keys and Connections."""

    def __init__(self, door, clock=time.monotonic) -> None:
        self.door, self.clock = door, clock
        self._lock = threading.Lock()
        self._binds: dict = {}

    def checked(self, s: dict):
        """(connection, call) once everything checks; Refused or Failed otherwise."""
        return self.door.listed_open(s, lambda c: c.get("answer") == "bytes", "not_a_bytes_call")

    def bound(self, s: dict, conn: dict, c: dict, key: str) -> dict:
        """The call's args with each bind checked and its takes filled; Refused("not_bound") when a value is not found."""
        args = dict(s["args"])
        canon = (s["as"], s["connection"], s["call"], json.dumps(args, sort_keys=True, separators=(",", ":")))
        now = self.clock()
        with self._lock:
            hit = self._binds.get(canon)
            if hit and hit[0] > now:
                return dict(hit[1])
        for arg, b in (c.get("bind") or {}).items():
            if arg not in args:
                raise Refused("not_bound")
            bc = (conn.get("calls") or {}).get(b["call"])
            if not isinstance(bc, dict) or bc.get("answer") == "bytes" or bc.get("stream"):
                raise Refused("not_bound")
            shared = {k: v for k, v in args.items() if k in (bc.get("args") or []) and k != arg}
            answer = declared_call.call(conn, b["call"], shared, key, person=s["as"])
            got = found(answer, b["at"], args[arg], b.get("take") or {})
            if got is None:
                raise Refused("not_bound")
            args.update(got)
        with self._lock:
            if len(self._binds) >= BIND_MAX:
                self._binds = {k: v for k, v in self._binds.items() if v[0] > now}
            if len(self._binds) < BIND_MAX:
                self._binds[canon] = (now + BIND_SECONDS, dict(args))
        return args

    def handle(self, raw: bytes, header: str, pq: str = ""):
        try:
            s = self.door.verify(raw, header, pq)
        except PermissionError:
            log_event("bytes_refused", level="warning", fields={"kind": "signature"})
            return signed.said({"detail": "Signature refused"}, 401)
        if shape(s):
            return signed.said({"detail": "Not a broker.v1 bytes"}, 400)
        try:
            conn, c = self.checked(s)
            key = self.door.keys.get(s["grant"], s["connection"])          # no key kept: grant_inactive, nothing sent
            args = self.bound(s, conn, c, key)
            code, headers, body = declared_call.open_bytes(conn, s["call"], args, key, s.get("range"), person=s["as"])
        except Refused as e:
            log_event("bytes_answered", fields={"call": s["call"], "status": "refused", "reason": e.reason})
            return signed.refused(e.reason)
        except Failed as e:
            log_event("bytes_answered", fields={"call": s["call"], "status": "failed", "reason": e.reason})
            return signed.failed(e.reason, e.retry_after)
        except StoreUnavailable:
            return signed.failed("store_unavailable", 30)
        log_event("bytes_opened", fields={"call": s["call"], "connection": s["connection"], "status": code})
        return StreamingResponse(body, status_code=code, headers={**headers, **signed.NO_STORE})


def build(bytes_door: BytesDoor) -> APIRouter:
    return signed.door(PATH, MAX_BODY, bytes_door.handle)
