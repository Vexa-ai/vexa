"""broker.v1 `POST /stream`: one feed of a Connection, held open under the owner's Grant (step 1).

1. the body is a broker.v1 `stream` and its Ed25519 signature is the core's (as routes_request.Door.verify: the exact bytes,
   `sent_at` within 60 s, a signature seen once);
2. the Connection is one the broker read (connections/catalog.py) and lists the call as a stream call; anything else is refused;
3. the Grant and its states are read from the core and checked (grants.check, with no run_as: the core's connections door);
4. the key kept under that Grant opens ONE socket for (connection, owner, args); a second call joins it (feed.py);
5. the call's opening message is sent; no message is read; each is answered as one line past the caller's replay mark:
   `{"mark": <n>, "line": "<the message as it came>"}`, one JSON object a line (application/x-ndjson).

Before any line: 401 a bad signature, 400 not a broker.v1 stream, 409 `{status: refused, reason}`, 503 `{status: failed,
reason, retry_after}`. It never answers a credential; reasons are fixed words.
"""
from __future__ import annotations

import json
import re
import time
from typing import Optional

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, StreamingResponse

from ..connections import catalog as cx
from . import declared_call, feed
from ..connections.grants import Failed, Refused, check as check_grant
from ..obs import log_event

PATH = "/stream"
MAX_BODY = 16 * 1024
WAIT = 15.0                          # the reader's re-check of the Grant, at least this often
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_NAME = re.compile(r"[a-z0-9][a-z0-9_.-]{0,63}")
_ARG = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]{0,63}")
_TIME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})")
STREAM_KEYS = {"v", "stream_id", "connection", "call", "args", "as", "grant", "after", "sent_at"}
NEED = {"v", "stream_id", "connection", "call", "args", "as", "grant", "sent_at"}


def _names_ok(s: dict) -> bool:
    if not all(isinstance(s.get(k), str) and _UUID.fullmatch(s[k]) for k in ("stream_id", "as", "grant")):
        return False
    if not all(isinstance(s.get(k), str) and _NAME.fullmatch(s[k]) for k in ("connection", "call")):
        return False
    return not re.search(r"(^|[._-])send([._-]|$)", s["call"])


def _arg_names_ok(a) -> bool:
    return isinstance(a, dict) and len(a) <= 32 and all(isinstance(k, str) and _ARG.fullmatch(k)
                                                        and not re.search(r"(?i)cookie|session", k) for k in a)


def shape(s) -> str:
    """'' when s is a broker.v1 `stream` (the shape core/api/automations.py _stream enforces)."""
    if not isinstance(s, dict) or not NEED <= set(s) or not set(s) <= STREAM_KEYS or s["v"] != 1:
        return "bad_stream"
    if not _names_ok(s):
        return "bad_stream"
    a = s["args"]
    scalar = (str, int, float, bool, type(None))
    if not _arg_names_ok(a):
        return "bad_stream"
    for v in a.values():
        if not (isinstance(v, scalar) or (isinstance(v, list) and len(v) <= 64 and all(isinstance(x, scalar) for x in v))):
            return "bad_stream"
    if "after" in s and (isinstance(s["after"], bool) or not isinstance(s["after"], int) or s["after"] < 0):
        return "bad_stream"
    if not isinstance(s["sent_at"], str) or not _TIME.fullmatch(s["sent_at"]):
        return "bad_stream"
    return ""


def _refused(reason: str):
    return JSONResponse({"status": "refused", "reason": reason}, 409, headers={"Cache-Control": "no-store"})


def _failed(reason: str, after: int):
    return JSONResponse({"status": "failed", "reason": reason, "retry_after": after}, 503, headers={"Cache-Control": "no-store"})


class StreamDoor:
    """Serves stream calls over the request door's signature check, Grant source, kept keys and Connections."""

    def __init__(self, door, feeds: Optional[feed.Feeds] = None, opener=None):
        self.door = door
        self.feeds = feeds or feed.Feeds(fault=lambda kind: log_event("feed_fault", level="warning", fields={"kind": kind}))
        self.opener = opener or feed.Client.connect          # tests pass a fake: (host, path, header, key) -> client

    def checked(self, s: dict):
        """(connection, call, grant body) once everything checks; Refused or Failed otherwise."""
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
        if c.get("stream") is not True:
            raise Refused("not_a_stream_call")
        why = cx.relay_pinned(conn, s["call"]) or cx.call_pinned(conn, s["call"])   # a relay call the pin names, on its path, by its sha256
        if why:
            raise Refused(why)
        if getattr(self.door, "e2e", None) is not None:
            self.door.e2e.guard(s)                      # an end-to-end Grant: its allow-list
        if set(s["args"]) - set(c.get("args") or []):
            raise Refused("undeclared_argument")
        grant, states = self.door.grants.fetch(s["grant"])
        if grant is None:
            raise Refused("grant_missing")
        check_grant(request=s, grant=grant, states=states, connection=conn, broker_id=self.door.broker_id, now=self.door.now())
        return conn, c

    def still_ok(self, s: dict):
        def ok() -> bool:
            try:
                self.checked(s)
                self.door.keys.get(s["grant"], s["connection"])
                return True
            except (Refused, Failed):
                return False
        return ok

    def open(self, s: dict, conn: dict, c: dict):
        used: set = set()
        path = declared_call.fill(c["path"], s["args"], used)
        opening = declared_call.fill_text(c["open"], s["args"])
        first = declared_call.fill_first(c["first"], s["args"]) if "first" in c else None
        hdr = conn.get("key_header")
        door = self.door

        def opener():
            key = door.keys.get(s["grant"], s["connection"])
            return self.opener(conn["host"], path, hdr or "Authorization", key if hdr else "Bearer " + key)
        canon = json.dumps(s["args"], sort_keys=True, separators=(",", ":"))
        return self.feeds.join((s["connection"], s["as"], cx.digest(c), canon), opener, opening, self.still_ok(s), first)

    def handle(self, raw: bytes, header: str, pq: str = ""):
        try:
            s = self.door.verify(raw, header, pq)
        except PermissionError:
            log_event("stream_refused", level="warning", fields={"kind": "signature"})
            return JSONResponse({"detail": "Signature refused"}, 401, headers={"Cache-Control": "no-store"})
        if shape(s):
            return JSONResponse({"detail": "Not a broker.v1 stream"}, 400, headers={"Cache-Control": "no-store"})
        try:
            conn, c = self.checked(s)
            self.door.keys.get(s["grant"], s["connection"])          # no key kept: grant_inactive, and no socket
            f = self.open(s, conn, c)
        except Refused as e:
            log_event("stream_answered", fields={"call": s["call"], "status": "refused", "reason": e.reason})
            return _refused(e.reason)
        except Failed as e:
            return _failed(e.reason, max(1, min(int(e.retry_after), 3600)))
        except feed.Full:
            return _failed("too_many_feeds", 30)
        log_event("stream_opened", fields={"call": s["call"], "connection": s["connection"]})
        return StreamingResponse(self.lines(f, s), media_type="application/x-ndjson", headers={"Cache-Control": "no-store"})

    def lines(self, f, s):
        mark, ok = int(s.get("after") or 0), self.still_ok(s)
        recheck = time.monotonic() + WAIT
        try:
            while True:
                got = self.feeds.after(f, mark, 1.0)
                if got is None:
                    return
                for m, text in got:
                    mark = m
                    yield (json.dumps({"mark": m, "line": text}, separators=(",", ":")) + "\n").encode()
                if time.monotonic() >= recheck:
                    recheck = time.monotonic() + WAIT
                    if not ok():
                        return
        finally:
            self.feeds.leave(f)


def build(stream_door: StreamDoor) -> APIRouter:
    router = APIRouter()

    @router.post(PATH)
    async def stream_door_route(request: Request):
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
        return await run_in_threadpool(stream_door.handle, bytes(raw), request.headers.get("brain-signature", ""),
                                      request.headers.get("brain-signature-pq", ""))

    return router


def unconfigured() -> APIRouter:
    """The brain profile without the request door: /stream exists and refuses, nothing else."""
    router = APIRouter()

    @router.post(PATH)
    def stream_door_route():
        return JSONResponse({"detail": "No request door configured"}, 503, headers={"Cache-Control": "no-store"})

    return router
