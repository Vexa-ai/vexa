"""One signed POST and what its answer means. The first send and every retry go through here."""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from enum import Enum
from typing import AbstractSet, Any, Dict, Optional

from vexa_meeting_api.events.webhooks.ports import Transport
from vexa_meeting_api.events.webhooks.signing import build_headers
from vexa_shared.outbound_url import HostUnresolvedError


class Outcome(str, Enum):
    DELIVERED = "delivered"   # 2xx
    REFUSED = "refused"       # 3xx, and 4xx other than 429: a redirect is not followed, a retry cannot help
    RETRYABLE = "retryable"   # 5xx, 429, a refusal the caller says can pass, or the transport raised


@dataclass(frozen=True)
class Attempt:
    outcome: Outcome
    status_code: Optional[int] = None
    error: Optional[str] = None           # "HTTP <code>" or a transport category, never receiver text
    exception_text: Optional[str] = None  # what went wrong as text, for the caller's own result


async def post_signed(
    transport: Transport,
    url: str,
    envelope: Dict[str, Any],
    webhook_secret: Optional[str],
    *,
    passing: AbstractSet[int] = frozenset(),
) -> Attempt:
    """Serialize, sign with the current time, POST, classify. A failed send is a result, not an exception.
    `passing`: statuses that this receiver's refusal may get over, so they are worth another try."""
    body = json.dumps(envelope).encode()
    headers = build_headers(webhook_secret, body, timestamp=str(int(time.time())))
    try:
        code = getattr(await transport(url, body, headers), "status_code", 0)
    except Exception as error:  # noqa: BLE001 — any transport failure is worth another try
        return Attempt(Outcome.RETRYABLE, error=transport_error_category(error), exception_text=str(error))
    if code < 300:
        return Attempt(Outcome.DELIVERED, status_code=code)
    if code >= 500 or code == 429 or code in passing:
        return Attempt(Outcome.RETRYABLE, status_code=code, error=f"HTTP {code}",
                       exception_text=f"retryable status {code}")
    return Attempt(Outcome.REFUSED, status_code=code, error=f"HTTP {code}")


def transport_error_category(error: Exception) -> str:
    """`transport_timeout`, `transport_connection_error` or `transport_exception`: the text is attacker-controlled."""
    if isinstance(error, HostUnresolvedError):
        return "transport_connection_error"
    name = type(error).__name__.lower()
    if "timeout" in name:
        return "transport_timeout"
    if "connect" in name or "network" in name:
        return "transport_connection_error"
    return "transport_exception"
