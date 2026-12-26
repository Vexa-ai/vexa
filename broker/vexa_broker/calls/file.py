"""broker.v1 `POST /bytes`: a call a Connection declares with `answer: bytes`, its answer passed on as it arrives, under the owner's
Grant (playback, 29 Nov 2026). Nothing here is written for one Connection or one kind of file.

1. the body is a broker.v1 `bytes` and its Ed25519 signature is the core's (as routes_request.Door.verify: the exact bytes, `sent_at`
   within 60 s, a signature seen once);
2. the Connection is one the broker read (connections/catalog.py) and declares the call with `answer: bytes`; the caller's args are only
   the call's declared args that its `bind` does not `take` (a taken value is never the caller's);
3. the Grant and its states are read from the core and checked (grants.check, with no run_as: the core's connections door);
4. each `bind` is checked: its call is made with the same person's key and the args both calls declare, and the argument's value
   must be found at `at` in that answer; `take` fills the other args from the item that matched. Not found: refused, nothing sent.
   A bind that passed is kept BIND_SECONDS for (owner, connection, call, args), so the ranges of one play make one check;
5. the call is made with `range` passed as it is; the answer's status must be 200 or 206 and its content type one of `types`;
   its bytes are passed on as they arrive, at most `max_bytes` (counted while streaming: past it the stream is cut).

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

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, StreamingResponse

from ..connections import catalog as cx
from . import declared_call
from ..connections.grants import Failed, Refused, check as check_grant
from ..obs import log_event

PATH = "/bytes"
MAX_BODY = 16 * 1024
BIND_SECONDS = 30.0
BIND_MAX = 2000
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_NAME = re.compile(r"[a-z0-9][a-z0-9_.-]{0,63}")
_ARG = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]{0,63}")
_TIME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})")
_RANGE = re.compile(r"bytes=[0-9]{1,12}-([0-9]{1,12})?")
BYTES_KEYS = {"v", "bytes_id", "connection", "call", "args", "as", "grant", "range", "sent_at"}
NEED = BYTES_KEYS - {"range"}


def _names_ok(s: dict) -> bool:
    if not all(isinstance(s.get(k), str) and _UUID.fullmatch(s[k]) for k in ("bytes_id", "as", "grant")):
        return False
    if not all(isinstance(s.get(k), str) and _NAME.fullmatch(s[k]) for k in ("connection", "call")):
        return False
    return not re.search(r"(^|[._-])send([._-]|$)", s["call"])


def _arg_names_ok(a) -> bool:
    return isinstance(a, dict) and len(a) <= 32 and all(isinstance(k, str) and _ARG.fullmatch(k)
                                                        and not re.search(r"(?i)cookie|session", k) for k in a)


def shape(s) -> str:
    """'' when s is a broker.v1 `bytes`."""
    if not isinstance(s, dict) or not NEED <= set(s) or not set(s) <= BYTES_KEYS or s["v"] != 1:
        return "bad_bytes"
    if not _names_ok(s):
        return "bad_bytes"
    a = s["args"]
    scalar = (str, int, float, bool, type(None))
    if not _arg_names_ok(a):
        return "bad_bytes"
    if not all(isinstance(v, scalar) for v in a.values()):
        return "bad_bytes"
    if "range" in s and not (isinstance(s["range"], str) and _RANGE.fullmatch(s["range"])):
        return "bad_bytes"
    if not isinstance(s["sent_at"], str) or not _TIME.fullmatch(s["sent_at"]):
        return "bad_bytes"
    return ""


def _refused(reason: str):
    return JSONResponse({"status": "refused", "reason": reason}, 409, headers={"Cache-Control": "no-store"})


def _failed(reason: str, after: int):
    return JSONResponse({"status": "failed", "reason": reason, "retry_after": after}, 503, headers={"Cache-Control": "no-store"})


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
        conns = self.door.connections
        conn = conns.get(s["connection"]) if conns is not None else None
        if conn is None:
            raise Refused("undeclared_connection")
        why = cx.person_pinned(conn)                    # a person's kept key goes only to a person's pinned Connection
        if why:
            raise Refused(why)
        c = (conn.get("calls") or {}).get(s["call"])
        if not isinstance(c, dict):
            raise Refused("undeclared_call")
        if c.get("answer") != "bytes":
            raise Refused("not_a_bytes_call")
        why = cx.relay_pinned(conn, s["call"]) or cx.call_pinned(conn, s["call"]) \
            or next((w for b in (c.get("bind") or {}).values() for w in [cx.call_pinned(conn, b.get("call"))] if w), "")
        if why:                                        # a relay call the pin names, on its path; it and its bind calls by sha256, before the key
            raise Refused(why)
        if getattr(self.door, "e2e", None) is not None:  # an end-to-end Grant: its allow-list, for the call and each bind call
            for name in [s["call"]] + [b.get("call") for b in (c.get("bind") or {}).values()]:
                self.door.e2e.guard(dict(s, call=name))
        taken = {a for b in (c.get("bind") or {}).values() for a in (b.get("take") or {})}
        if set(s["args"]) - (set(c.get("args") or []) - taken):
            raise Refused("undeclared_argument")
        grant, states = self.door.grants.fetch(s["grant"])
        if grant is None:
            raise Refused("grant_missing")
        check_grant(request=s, grant=grant, states=states, connection=conn, broker_id=self.door.broker_id, now=self.door.now())
        return conn, c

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
            return JSONResponse({"detail": "Signature refused"}, 401, headers={"Cache-Control": "no-store"})
        if shape(s):
            return JSONResponse({"detail": "Not a broker.v1 bytes"}, 400, headers={"Cache-Control": "no-store"})
        try:
            conn, c = self.checked(s)
            key = self.door.keys.get(s["grant"], s["connection"])          # no key kept: grant_inactive, nothing sent
            args = self.bound(s, conn, c, key)
            code, headers, body = declared_call.open_bytes(conn, s["call"], args, key, s.get("range"), person=s["as"])
        except Refused as e:
            log_event("bytes_answered", fields={"call": s["call"], "status": "refused", "reason": e.reason})
            return _refused(e.reason)
        except Failed as e:
            log_event("bytes_answered", fields={"call": s["call"], "status": "failed", "reason": e.reason})
            return _failed(e.reason, max(1, min(int(e.retry_after), 3600)))
        log_event("bytes_opened", fields={"call": s["call"], "connection": s["connection"], "status": code})
        return StreamingResponse(body, status_code=code, headers=dict(headers, **{"Cache-Control": "no-store"}))


def build(bytes_door: BytesDoor) -> APIRouter:
    router = APIRouter()

    @router.post(PATH)
    async def bytes_door_route(request: Request):
        try:
            if int(request.headers.get("content-length") or 0) > MAX_BODY:
                return JSONResponse({"detail": "Body too large"}, 413, headers={"Cache-Control": "no-store"})
        except ValueError:
            return JSONResponse({"detail": "Bad length"}, 400, headers={"Cache-Control": "no-store"})
        raw = bytearray()
        async for chunk in request.stream():
            raw += chunk
            if len(raw) > MAX_BODY:
                return JSONResponse({"detail": "Body too large"}, 413, headers={"Cache-Control": "no-store"})
        from starlette.concurrency import run_in_threadpool  # noqa: PLC0415
        return await run_in_threadpool(bytes_door.handle, bytes(raw), request.headers.get("brain-signature", ""),
                                      request.headers.get("brain-signature-pq", ""))

    return router


def unconfigured() -> APIRouter:
    """The brain profile without the request door: /bytes exists and refuses, nothing else."""
    router = APIRouter()

    @router.post(PATH)
    def bytes_door_route():
        return JSONResponse({"detail": "No request door configured"}, 503, headers={"Cache-Control": "no-store"})

    return router
