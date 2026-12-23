"""This service's log lines: the shared log (`vexa_shared.logs`) under the name `runtime`."""
from __future__ import annotations

from vexa_shared.logs import make_log_event, make_trace_middleware

log_event = make_log_event("runtime")
TraceMiddleware = make_trace_middleware()   # a caller's X-Trace-Id is carried into this service's lines
