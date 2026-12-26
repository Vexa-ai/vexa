"""Refuse an over-size request body with 413 before any route reads it.

The cap holds on every route and for every type of body. Only a file (a ``meeting-bundle.v1`` zip, audio)
sent to one of the rows that relay it as a stream goes past it, and the service behind those rows bounds it.
A structured body (JSON, text, url-encoded forms, or one that names no type) is held to the cap there too.
"""

from __future__ import annotations

import json
import re

#: The largest request body the edge accepts, but for a file on a row in ``_FILE_ROWS``.
MAX_BODY_BYTES = 1024 * 1024

#: The POST rows whose body is relayed piece by piece and never held (``MeetingApi.forward_file``).
_FILE_ROWS = re.compile(r"/meetings/(?:import|upload|[^/]+/export)")


def _structured(content_type: bytes) -> bool:
    """Whether this Content-Type names a structured body, not a file."""
    media = content_type.split(b";", 1)[0].strip().lower()
    return (not media or media.startswith(b"text/") or media.endswith(b"json")
            or media == b"application/x-www-form-urlencoded")


def _capped(scope, content_type: bytes) -> bool:
    """Whether this request's body is held to MAX_BODY_BYTES."""
    takes_a_file = scope["method"] == "POST" and _FILE_ROWS.fullmatch(scope["path"]) is not None
    return not takes_a_file or _structured(content_type)


def _too_large_body() -> bytes:
    return json.dumps({"detail": f"request body is larger than {MAX_BODY_BYTES} bytes"}).encode()


class BodyLimitMiddleware:
    """Pure ASGI: refuse on a declared Content-Length, and count streamed bytes otherwise."""

    def __init__(self, app, max_bytes: int = MAX_BODY_BYTES):
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send):
        """Answer 413 for a body over the cap, by its declared length or as it is read."""
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = {k.lower(): v for k, v in scope.get("headers") or []}
        if not _capped(scope, headers.get(b"content-type", b"")):
            return await self.app(scope, receive, send)
        declared = headers.get(b"content-length")
        if declared is not None:
            try:
                if int(declared) > self.max_bytes:
                    return await self._refuse(send)
            except ValueError:
                pass

        # No length declared (chunked): count as the body streams. Past the limit the edge answers
        # 413 itself and tells the route the client went away, so nothing is forwarded; whatever
        # the route then tries to send is dropped.
        seen = 0
        started = False
        refused = False

        async def counting_receive():
            nonlocal seen, refused
            if refused:
                return {"type": "http.disconnect"}
            message = await receive()
            if message["type"] == "http.request":
                seen += len(message.get("body", b""))
                if seen > self.max_bytes:
                    refused = True
                    if not started:
                        await self._refuse(send)
                    return {"type": "http.disconnect"}
            return message

        async def guarded_send(message):
            nonlocal started
            if refused:
                return
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, counting_receive, guarded_send)
        except Exception:
            if not refused:
                raise

    async def _refuse(self, send):
        body = _too_large_body()
        await send({"type": "http.response.start", "status": 413,
                    "headers": [(b"content-type", b"application/json"),
                                (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})

