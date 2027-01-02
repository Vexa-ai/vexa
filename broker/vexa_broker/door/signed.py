"""What the doors share whose every call is signed in itself (`/request`, `/stream`, `/bytes`, `/own`, `/held/*`): how a call is read, when its
signature counts, the forms of what it names, and how it is answered. What a call may do is each door's own to say."""
from __future__ import annotations

import base64
import hashlib
import json
import re
import threading
import time
from datetime import datetime

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

SKEW = 60                                     # seconds a call may be old, or ahead of this clock
NO_STORE = {"Cache-Control": "no-store"}
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
NAME = re.compile(r"[a-z0-9][a-z0-9_.-]{0,63}")
TIME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})")


def each(form: re.Pattern, *values) -> bool:
    return all(isinstance(v, str) and form.fullmatch(v) for v in values)


def signature(header: str) -> bytes:
    if not header.startswith("ed25519="):
        raise PermissionError
    sig = header[8:]
    try:
        return base64.b64decode(sig + "=" * (-len(sig) % 4), altchars=b"-_", validate=True)
    except (ValueError, TypeError):
        raise PermissionError from None


def parsed(raw: bytes):
    """the JSON of a body, without NaN and Infinity; None for anything else"""
    def refuse(name):
        raise ValueError(name)
    try:
        return json.loads(raw, parse_constant=refuse)
    except (ValueError, TypeError, RecursionError):
        return None


class Heard:
    """The calls a door has heard. The signer signs every try afresh (a new `sent_at`), so the same signature twice is a replay."""

    def __init__(self):
        self._lock, self._seen = threading.Lock(), {}

    def call(self, raw: bytes, decoded: bytes, now: datetime) -> dict:
        """The body of a call whose signature was found good; PermissionError when it is no object, not of this minute, or a replay."""
        call = parsed(raw)
        if not isinstance(call, dict) or not each(TIME, call.get("sent_at")):
            raise PermissionError
        try:
            sent = datetime.fromisoformat(call["sent_at"].replace("Z", "+00:00"))
        except ValueError:
            raise PermissionError from None
        if abs((now - sent).total_seconds()) > SKEW:
            raise PermissionError
        key, at = hashlib.sha256(decoded).hexdigest(), time.monotonic()
        with self._lock:
            self._seen = {k: v for k, v in self._seen.items() if at - v <= 2 * SKEW}
            if key in self._seen:
                raise PermissionError
            self._seen[key] = at
        return call


def said(body: dict, status: int = 200) -> JSONResponse:
    return JSONResponse(body, status, headers=NO_STORE)


def refused(reason: str) -> JSONResponse:
    return said({"status": "refused", "reason": reason}, 409)


def failed(reason: str, after) -> JSONResponse:
    return said({"status": "failed", "reason": reason, "retry_after": max(1, min(int(after), 3600))}, 503)


def door(path: str, most: int, handle) -> APIRouter:
    """A door: a body of at most `most` bytes, given in a thread to `handle(body, signature, post-quantum signature)`."""
    router = APIRouter()

    @router.post(path)
    async def signed(request: Request):
        length = request.headers.get("content-length") or "0"
        if not length.isdecimal():
            return said({"detail": "Bad length"}, 400)
        raw, large = bytearray(), {"detail": "Body too large"}
        if int(length) > most:
            return said(large, 413)
        async for chunk in request.stream():
            raw += chunk
            if len(raw) > most:
                return said(large, 413)
        return await run_in_threadpool(handle, bytes(raw), request.headers.get("brain-signature", ""),
                                       request.headers.get("brain-signature-pq", ""))
    return router


def shut(path: str, detail: str) -> APIRouter:
    """A door this deployment has no settings for: it exists and refuses, nothing else."""
    router = APIRouter()
    router.post(path)(lambda: said({"detail": detail}, 503))
    return router
