"""What the lines of one request share: its trace id, its user and the worker session behind it.

A caller's ``X-Trace-Id`` is reused and one is made only when there is none, so one id follows a request
through every service. The values are bound to the request being handled, never to the process.
"""
from __future__ import annotations

import contextvars
import time
import uuid
from typing import Any, Callable, Optional

TRACE_HEADER = "x-trace-id"
_HEADER = TRACE_HEADER.encode("latin-1")

_trace_id: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar("trace_id", default=None)
_user_id: contextvars.ContextVar[Optional[Any]] = contextvars.ContextVar("user_id", default=None)
_session: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar("session", default=None)


def make_trace_middleware(log_event: Optional[Callable[..., dict]] = None, *, edge: bool = False) -> type:
    """The middleware that binds the trace id and sends it back on the response.

    With ``log_event`` it also writes a line when a request arrives and one when it is answered or
    fails: method, path without its query, and status. At the ``edge``, where a request first enters,
    only the arrival is written, and it says whether the trace id was made here.
    """

    class TraceMiddleware:
        def __init__(self, app) -> None:
            self.app = app

        async def __call__(self, scope, receive, send) -> None:
            if scope["type"] != "http":
                await self.app(scope, receive, send)
                return
            incoming = _incoming_trace_id(scope)
            trace_id = incoming or new_trace_id()
            scope.setdefault("state", {})["trace_id"] = trace_id
            request = {"method": scope.get("method", ""), "path": scope.get("path", "")}
            status = 500
            started = time.monotonic()

            async def send_with_trace_id(message) -> None:
                nonlocal status
                if message["type"] == "http.response.start":
                    status = message["status"]
                    kept = [(k, v) for k, v in message.get("headers", []) if k.lower() != _HEADER]
                    message = {**message, "headers": [*kept, (_HEADER, trace_id.encode("latin-1"))]}
                await send(message)

            bound = [(_trace_id, _trace_id.set(trace_id)), (_session, _session.set(None)),
                     (_user_id, _user_id.set(_user_id.get()))]
            try:
                if log_event is None:
                    await self.app(scope, receive, send_with_trace_id)
                    return
                if edge:
                    log_event("request_received", audience="system", level="debug", span="edge",
                              fields={**request, "minted": incoming is None})
                    await self.app(scope, receive, send_with_trace_id)
                    return
                log_event("request_received", audience="system", level="debug", fields=request)
                try:
                    await self.app(scope, receive, send_with_trace_id)
                except Exception as exc:
                    log_event("request_failed", audience="system", level="error",
                              fields={**request, "error": type(exc).__name__})
                    raise
                log_event("request_completed", audience="system",
                          level="warning" if status >= 500 else "debug",
                          fields={**request, "status": status,
                                  "duration_ms": round((time.monotonic() - started) * 1000, 1)})
            finally:
                for variable, token in reversed(bound):
                    variable.reset(token)

    return TraceMiddleware


def _incoming_trace_id(scope) -> Optional[str]:
    for name, value in scope.get("headers") or ():
        if name.lower() == _HEADER:
            return value.decode("latin-1").strip() or None
    return None


# ── the trace id ───────────────────────────────────────────────────────────────────────────────────

def new_trace_id() -> str:
    """A fresh trace id: hex, no dashes."""
    return uuid.uuid4().hex


def get_trace_id() -> Optional[str]:
    """The trace id bound to this request, if any."""
    return _trace_id.get()


def set_trace_id(trace_id: str) -> contextvars.Token:
    """Bind a trace id; the token undoes it."""
    return _trace_id.set(trace_id)


def reset_trace_id(token: contextvars.Token) -> None:
    """Undo ``set_trace_id``."""
    _trace_id.reset(token)


def trace_headers() -> dict:
    """The trace header for a call to another service of this deployment, ``{}`` when unbound. Never sent
    to a third party."""
    trace_id = _trace_id.get()
    return {"X-Trace-Id": trace_id} if trace_id else {}


# ── the user and the worker session ───────────────────────────────────────────────────────────────

def get_user_id() -> Optional[Any]:
    """The caller bound to this request, if any."""
    return _user_id.get()


def set_user_id(user_id: Any) -> contextvars.Token:
    """Bind the caller, so every later line of this request names them."""
    return _user_id.set(user_id)


def get_session() -> Optional[str]:
    """The worker's session bound to this request, if any."""
    return _session.get()


def set_session(value: Optional[str]) -> contextvars.Token:
    """Bind the worker's session. The value comes only from a delegation token that has verified, never
    from a request header."""
    return _session.set(str(value or "").strip() or None)


def reset_session(token: contextvars.Token) -> None:
    """Undo ``set_session``."""
    _session.reset(token)
