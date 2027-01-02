"""broker.v1 `POST /stream`: one feed of a Connection, held open under the owner's Grant.

1. the body is a broker.v1 `stream` and its Ed25519 signature is the core's (as request.Door.verify: the exact bytes,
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

import asyncio
import json
import time
from typing import Optional

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool

from ..connections import catalog as cx
from . import declared_call, feed
from .request import open_shape
from ..connections.grants import Failed, Refused
from ..door import signed
from ..obs import log_event
from ..store import StoreUnavailable

PATH = "/stream"
MAX_BODY = 16 * 1024                    # bytes of the question
WAIT = 15.0                          # the reader's re-check of the Grant, at least this often


def shape(s) -> str:
    """'' when s is a broker.v1 `stream`."""
    after = s.get("after", 0) if isinstance(s, dict) else 0
    return "" if open_shape(s, "stream_id", "after") and type(after) is int and after >= 0 else "bad_stream"


class StreamDoor:
    """Serves stream calls over the request door's signature check, Grant source, kept keys and Connections."""

    def __init__(self, door, feeds: Optional[feed.Feeds] = None, opener=None):
        self.door = door
        self.feeds = feeds or feed.Feeds(fault=lambda kind: log_event("feed_fault", level="warning", fields={"kind": kind}))
        self.opener = opener or feed.Client.connect          # tests pass a fake: (host, path, header, key) -> client

    def checked(self, s: dict):
        """(connection, call) once everything checks; Refused or Failed otherwise."""
        return self.door.listed_open(s, lambda c: c.get("stream") is True, "not_a_stream_call")

    def still_ok(self, s: dict):
        def ok() -> bool:
            try:
                self.checked(s)
                self.door.keys.get(s["grant"], s["connection"])
                return True
            except (Refused, Failed, StoreUnavailable):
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
            return signed.said({"detail": "Signature refused"}, 401)
        if shape(s):
            return signed.said({"detail": "Not a broker.v1 stream"}, 400)
        try:
            conn, c = self.checked(s)
            self.door.keys.get(s["grant"], s["connection"])          # no key kept: grant_inactive, and no socket
            f = self.open(s, conn, c)
        except Refused as e:
            log_event("stream_answered", fields={"call": s["call"], "status": "refused", "reason": e.reason})
            return signed.refused(e.reason)
        except Failed as e:
            return signed.failed(e.reason, e.retry_after)
        except StoreUnavailable:
            return signed.failed("store_unavailable", 30)
        except feed.Full:
            return signed.failed("too_many_feeds", 30)
        log_event("stream_opened", fields={"call": s["call"], "connection": s["connection"]})
        return StreamingResponse(self.lines(f, s), media_type="application/x-ndjson", headers=signed.NO_STORE)

    async def lines(self, f, s):
        """Who waits here holds no thread: the server has forty, and all other calls need them."""
        mark, ok = int(s.get("after") or 0), self.still_ok(s)
        recheck = time.monotonic() + WAIT
        try:
            while True:
                got = self.feeds.after(f, mark, 0)
                if got is None:
                    return
                for m, text in got:
                    mark = m
                    yield (json.dumps({"mark": m, "line": text}, separators=(",", ":")) + "\n").encode()
                if time.monotonic() >= recheck:
                    recheck = time.monotonic() + WAIT
                    if not await run_in_threadpool(ok):
                        return
                await asyncio.sleep(feed.TICK)
        finally:
            self.feeds.leave(f)


def build(stream_door: StreamDoor) -> APIRouter:
    return signed.door(PATH, MAX_BODY, stream_door.handle)
