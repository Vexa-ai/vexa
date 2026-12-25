"""``POST /connect``, and the door for a route forwarded with no key (a call's guests use it too, ``calls.py``).

A sign-in verified elsewhere is exchanged for its Vexa user and that user's key. The ID token in the body is
the only credential, and Identity verifies it. So there is no caller to admit: the gateway caps the body and
the calls from each address, strips every header a caller may not set, adds no identity, and passes the
answer on unchanged.
"""
from __future__ import annotations

import json
import time
from collections import OrderedDict
from typing import Callable, Optional

import httpx
from fastapi import FastAPI, Request, Response

from vexa_gateway.admission import is_authority_header
from vexa_gateway.admission.admission import CONNECTION_HEADERS
from vexa_gateway.forward.http import fault_response
from vexa_gateway.logs import TRACE_HEADER, get_trace_id, log_event
from vexa_gateway.ports import DownstreamClient

CONNECT_MAX_BODY_BYTES = 32 * 1024      # one ID token: signin.v1 caps it at 16384 characters
CONNECT_BURST = 10                      # calls an address may make at once
CONNECT_REFILL_PER_SEC = 10 / 60        # and how fast they come back
CONNECT_MAX_ADDRESSES = 10000           # addresses remembered; rotating addresses cannot grow memory

#: Such a route takes no key, so one a client sends anyway goes no further.
_NOT_FORWARDED = CONNECTION_HEADERS | {"x-api-key", "authorization", "cookie"}


class AddressCap:
    """A token bucket for each caller address, forgetting the least recently seen past its size.

    An address that comes back after it was forgotten starts with a full bucket.
    """

    def __init__(self, *, capacity: float = CONNECT_BURST, refill_per_sec: float = CONNECT_REFILL_PER_SEC,
                 max_addresses: int = CONNECT_MAX_ADDRESSES, clock=None) -> None:
        if capacity <= 0 or refill_per_sec < 0 or max_addresses < 1:
            raise ValueError("capacity > 0, refill_per_sec >= 0 and max_addresses >= 1")
        self._capacity = float(capacity)
        self._refill = float(refill_per_sec)
        self._max = int(max_addresses)
        self._clock = clock or time.monotonic
        self._buckets: "OrderedDict[str, tuple]" = OrderedDict()   # address -> (tokens, when)

    def __len__(self) -> int:
        """Addresses remembered."""
        return len(self._buckets)

    def allow(self, address: str) -> bool:
        """Take one token for ``address``; False when it has none."""
        now = self._clock()
        tokens, then = self._buckets.pop(address, (self._capacity, now))
        tokens = min(self._capacity, tokens + (now - then) * self._refill)
        allowed = tokens >= 1.0
        self._buckets[address] = (tokens - 1.0 if allowed else tokens, now)
        while len(self._buckets) > self._max:
            self._buckets.popitem(last=False)
        return allowed


def register(app: FastAPI, downstream: DownstreamClient, identity_url: str,
             limiter: Optional[AddressCap] = None) -> None:
    """Register ``POST /connect``. ``limiter`` is anything with ``allow(address)``."""
    door = KeylessDoor(downstream, limiter if limiter is not None else AddressCap())

    @app.post("/connect")
    async def connect(request: Request):
        return await door.forward(request, f"{identity_url}/connect")


class KeylessDoor:
    """Forwards a POST whose body is its only credential, and which its service verifies. `limiter` is anything
    with ``allow(address)``."""

    def __init__(self, downstream: DownstreamClient, limiter) -> None:
        self._downstream = downstream
        self._limiter = limiter
        self._address_of = _AddressReader()

    async def forward(self, request: Request, url: str, *,
                      counted_for: Optional[Callable[[bytes], str]] = None) -> Response:
        """``counted_for`` reads from the body whom the call is counted for, when not for the address it comes from."""
        declared = request.headers.get("content-length")
        if declared is not None and declared.isdigit() and int(declared) > CONNECT_MAX_BODY_BYTES:
            return _too_large()
        if counted_for is None and not self._limiter.allow(self._address_of(request)):
            return _too_many()
        content = await _capped_body(request)
        if content is None:
            return _too_large()
        if counted_for is not None and not self._limiter.allow(counted_for(content)):
            return _too_many()
        if not content.strip():
            return _refused(400, "a body is required")

        headers = {name.lower(): value for name, value in request.headers.items()
                   if name.lower() not in _NOT_FORWARDED and not is_authority_header(name)}
        headers[TRACE_HEADER] = get_trace_id() or ""
        try:
            answer = await self._downstream.request("POST", url, headers=headers, content=content)
        except (httpx.InvalidURL, httpx.RequestError) as error:
            return fault_response(url, error)
        log_event("downstream_forwarded", audience="system", level="debug", span="proxy",
                  fields={"method": "POST", "path": url, "downstream_status": answer.status_code})
        return Response(content=answer.content, status_code=answer.status_code,
                        media_type=answer.headers.get("content-type", "application/json"))


class _AddressReader:
    """The caller's address as the address guard resolves it: through the proxies the operator trusts
    (GUARD_TRUSTED_PROXIES) and no others, so a forged X-Forwarded-For is ignored. The settings are read at
    the first call, since the guard's library is only in the service's own environment."""

    def __init__(self) -> None:
        self._config = None

    def __call__(self, request: Request) -> str:
        from vexa_gateway.admission.address_guard import build_guard_config, resolve_ws_client_ip  # noqa: PLC0415
        if self._config is None:
            self._config = build_guard_config()
        return resolve_ws_client_ip(request, self._config)


async def _capped_body(request: Request) -> Optional[bytes]:
    """The body, or None once it passes the cap: reading stops there, whatever length was declared."""
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > CONNECT_MAX_BODY_BYTES:
            return None
    return body


def _too_many() -> Response:
    return _refused(429, "Rate limit exceeded", {"Retry-After": "6"})


def _too_large() -> Response:
    return _refused(413, f"request body is larger than {CONNECT_MAX_BODY_BYTES} bytes")


def _refused(status_code: int, detail: str, headers: Optional[dict] = None) -> Response:
    return Response(content=json.dumps({"detail": detail}), status_code=status_code,
                    media_type="application/json", headers=headers)
