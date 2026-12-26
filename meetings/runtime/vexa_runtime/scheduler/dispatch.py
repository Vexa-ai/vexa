"""Firing one job: the HTTP request it carries."""
from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from typing import Any, Callable

logger = logging.getLogger("vexa_runtime.dispatch")

Dispatch = Callable[[dict[str, Any]], dict[str, Any]]   # a job's request → {"status_code": ...}


class DispatchError(Exception):
    """The request could not be delivered this time. The scheduler retries it."""


def http_dispatch(request: dict) -> dict:
    """Send the request. A 5xx or an unreachable host raises DispatchError, which is retried; a
    4xx is the receiver's answer and is returned, not retried."""
    body = request.get("body")
    data = None
    if body is not None:
        data = (body if isinstance(body, str) else json.dumps(body)).encode()
    headers = {"Content-Type": "application/json", **(request.get("headers") or {})}
    call = urllib.request.Request(
        request["url"], data=data, headers=headers, method=request.get("method", "POST"),
    )
    try:
        with urllib.request.urlopen(call, timeout=request.get("timeout", 30)) as answer:
            return {"status_code": answer.status}
    except urllib.error.HTTPError as e:
        if e.code >= 500:
            raise DispatchError(f"{request['url']} -> {e.code}") from e
        logger.warning("schedule dispatch %s -> %s (not retried)", request["url"], e.code)
        return {"status_code": e.code, "error": e.reason}
    except urllib.error.URLError as e:   # connection refused, or no such host
        raise DispatchError(f"{request['url']} unreachable: {e.reason}") from e
