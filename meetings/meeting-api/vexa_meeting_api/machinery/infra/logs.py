"""The service's log line and its trace id: `vexa_shared.logs`, bound to this service's name."""
import traceback

from vexa_shared.logs import make_log_event, make_trace_middleware

log_event = make_log_event("meeting-api")
#: Writes no line of its own for a request.
TraceMiddleware = make_trace_middleware()


def fault_name(error: BaseException) -> str:
    """What failed, by its type and the database's own code. A database error's message can quote the row
    it refused, and that is what somebody said, so a line about a failed write never carries the message."""
    cause = getattr(error, "orig", None) or error
    code = getattr(cause, "sqlstate", None)
    return f"{type(cause).__name__}{f' {code}' if code else ''}"


def fault_trace(error: BaseException) -> str:
    """``fault_name`` and the lines of code it passed through, for a fault nobody expects."""
    return f"{fault_name(error)}\n{''.join(traceback.format_tb(error.__traceback__))}"
