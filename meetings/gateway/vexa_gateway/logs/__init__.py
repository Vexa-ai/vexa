"""This service's log lines: the shared log (`vexa_shared.logs`) under the name `gateway`, and the
filter that keeps keys out of the web server's own lines (`scrub.py`).

The Gateway is where a request first enters, so its middleware writes one line per arrival and says
whether the trace id was made here.
"""
from __future__ import annotations

from typing import Any, Optional

from vexa_shared.logs import (TRACE_HEADER, capture, get_trace_id, make_log_event, make_trace_middleware,
                              new_trace_id, set_session, set_trace_id, set_user_id)

SERVICE = "gateway"
log_event = make_log_event(SERVICE)
TraceMiddleware = make_trace_middleware(log_event, edge=True)


def session_of_validation(user_data: Any) -> Optional[str]:
    """The session identity's validate answer names: ``delegation.unit``, only for a worker's token."""
    dlg = user_data.get("delegation") if isinstance(user_data, dict) else None
    unit = dlg.get("unit") if isinstance(dlg, dict) else None
    return str(unit).strip() if isinstance(unit, str) and unit.strip() else None


__all__ = [
    "SERVICE",
    "TRACE_HEADER",
    "TraceMiddleware",
    "capture",
    "get_trace_id",
    "log_event",
    "new_trace_id",
    "session_of_validation",
    "set_session",
    "set_trace_id",
    "set_user_id",
]
