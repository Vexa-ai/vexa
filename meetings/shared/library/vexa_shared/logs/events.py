"""The one writer of a log line: JSON to stdout, in the shape of logevent.v1.

No line holds a query string, an Authorization value, a token, a key or an email. A failure to write
never breaks a request.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from vexa_shared.logs.trace import get_session, get_trace_id, get_user_id, new_trace_id

_sink: Optional[list] = None


def make_log_event(service: str) -> Callable[..., dict]:
    """A ``log_event`` whose lines say they come from ``service``."""

    def log_event(
        event: str,
        *,
        audience: str,
        level: str = "info",
        span: Optional[str] = None,
        user_id: Any = None,
        meeting_id: Optional[str] = None,
        fields: Optional[dict] = None,
        stream=None,
    ) -> dict:
        """Write one line to stdout (or ``stream``) and return it. ``audience`` is ``system`` or
        ``user``. The trace id, the user and the worker's session come from the current request."""
        line: dict[str, Any] = {
            "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "level": level,
            "service": service,
            "trace_id": get_trace_id() or new_trace_id(),
            "audience": audience,
            "event": event,
        }
        user = user_id if user_id is not None else get_user_id()
        for name, value in (("span", span), ("user_id", user), ("meeting_id", meeting_id)):
            if value is not None:
                line[name] = value
        if get_session():
            line["session"] = get_session()
        if fields:
            line["fields"] = fields
        if _sink is not None:
            _sink.append(line)
        try:
            print(json.dumps(line, separators=(",", ":"), default=str), file=stream or sys.stdout, flush=True)
        except Exception:  # noqa: BLE001 — a log line never fails the request it describes
            pass
        return line

    return log_event


def capture(sink: Optional[list]) -> None:
    """For tests: also append every line to ``sink``; None stops it."""
    global _sink
    _sink = sink
