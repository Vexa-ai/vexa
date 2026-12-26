"""The shared log under this service's name: one JSON line per event (logevent.v1), tied to its request
by the trace id. No line holds a query string, a token, a key or an email.
"""
from vexa_shared.logs import (capture, get_session, make_log_event, make_trace_middleware, reset_session,
                              reset_trace_id, set_session, set_trace_id, trace_headers)

log_event = make_log_event("identity")
TraceMiddleware = make_trace_middleware(log_event)

__all__ = [
    "TraceMiddleware", "capture", "get_session", "log_event", "reset_session", "reset_trace_id",
    "set_session", "set_trace_id", "trace_headers",
]
