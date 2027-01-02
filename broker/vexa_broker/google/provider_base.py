"""What every provider adapter shares: the refusal a person can act on, the upstream-fault mapping,
the bearer header, and the two Gmail scopes.

The calendar sensor (`calendar_sync.py`) and the calls of the deployment `own` (`own_caller/`) import one definition;
`providers` re-exports the names its callers use.
"""
from __future__ import annotations

import httpx

from ..outside.faults import ProviderError as ProviderError, UpstreamFault

DRAFT_SCOPE = "https://www.googleapis.com/auth/gmail.compose"
READ_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"


#: httpx failures where no answer arrived at all: the provider is unreachable, not refusing.
NO_ANSWER = (httpx.TimeoutException, httpx.NetworkError, httpx.ProxyError)


def fault_for_status(status: int, message: str) -> UpstreamFault:
    """A non-refusal HTTP answer: 429 is a rate limit, anything else (5xx, unexpected) a bad answer."""
    return UpstreamFault("provider", "rate_limited" if status == 429 else "bad_answer", message)


def bearer(value) -> dict:
    return {"Authorization": "Bearer " + value["access_token"]}


