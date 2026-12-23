"""The service's log line and its trace id: `vexa_shared.logs`, bound to this service's name."""
from vexa_shared.logs import make_log_event, make_trace_middleware

log_event = make_log_event("meeting-api")
#: Writes no line of its own for a request.
TraceMiddleware = make_trace_middleware()
