"""Forwarding: send an admitted request to the service behind its row, and return the answer as it came.

``buffered`` is the ordinary call. ``streamed`` relays a large file. ``relay`` carries a stream whose upstream
decides what the answer is, and ``event_stream`` a row that promises server-sent events. Each admits the caller
first (``admission/admission.py``), and each names the hop that failed when the service does not answer: a slow
one is a 504, an unreachable one a 502.
"""
from __future__ import annotations

import asyncio
import json
import time
from contextlib import AsyncExitStack
from typing import Awaitable, Callable, Optional, Tuple, TypeVar, Union

import httpx
from fastapi import Request, Response
from fastapi.responses import StreamingResponse

from vexa_gateway.admission import Admission
from vexa_gateway.logs import log_event
from vexa_gateway.ports import DownstreamClient, StreamedResponse

#: While a service's container is replaced, no connection opens for a few seconds. A connection that never
#: opened sent nothing, so trying again is safe for every method: for this long, then the 502. A failure
#: after the request may have left is never repeated.
CONNECT_RETRY_WINDOW_S = 20.0
_CONNECT_BACKOFF_S = (0.25, 0.5, 1.0, 2.0)

#: The whole of a buffered forward, from the request's arrival, its admission and connection attempts included,
#: when the caller names no deadline, and the forward client's own deadline for each phase of one attempt.
#: THE HOPS ARE ORDERED (Vexa-ai/vexa#1783): each inner hop gives up before the one that called it, so the
#: hop that was slow is the one that says so — the MCP tool call waits 35 s (vexa_mcp.register.TOOL_TIMEOUT_S),
#: this forward 30 s, the credential broker's call to a connected service 12 s.
FORWARD_BUDGET_S = 30.0

#: Answer headers the MCP transport is carried by. Dropping `mcp-session-id` would break the session.
MCP_HEADERS = ("mcp-session-id", "mcp-protocol-version")

#: What a buffered answer keeps beside its type: a 206 without its range is refused by browsers, and
#: `retry-after` says when to try again. Length and encoding are left out, since the body arrives decoded.
BUFFERED_HEADERS = ("content-range", "accept-ranges", "content-disposition", "retry-after") + MCP_HEADERS

#: Nothing on the way may hold an event stream back.
UNBUFFERED = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}

T = TypeVar("T")


class Forwarder:
    """Forwards on behalf of admitted callers."""

    def __init__(self, admission: Admission, downstream: DownstreamClient) -> None:
        self._admission = admission
        self._downstream = downstream

    async def buffered(self, method: str, url: str, request: Request, *, api_key: Optional[str] = None,
                       timeout: Optional[float] = None) -> Response:
        """The ordinary forward: admit, send, return the service's status and body unchanged.

        ``timeout`` replaces the client's own deadline for this one call, and is then also the deadline of the
        whole forward; without it the whole forward has ``FORWARD_BUDGET_S``. Both count from the request's
        arrival, so the time admission took is spent from them.
        """
        arrived = time.monotonic()
        headers, refusal = await self._admission.admit(method, request, api_key=api_key)
        if refusal is not None:
            return refusal
        content = await request.body()
        deadline = {} if timeout is None else {"timeout": timeout}

        async def send():
            return await self._downstream.request(
                method, url, headers=headers, params=dict(request.query_params) or None, content=content, **deadline)

        left = (FORWARD_BUDGET_S if timeout is None else timeout) - (time.monotonic() - arrived)
        try:
            async with asyncio.timeout(max(left, 0.0)):
                answer = await _until_connected(send)
        except TimeoutError:
            return fault_response(url, httpx.TimeoutException("the forward's deadline passed"), method=method)
        except (httpx.InvalidURL, httpx.RequestError) as error:
            return fault_response(url, error, method=method)
        _log("downstream_forwarded", method, url, answer.status_code)
        return Response(content=answer.content, status_code=answer.status_code,
                        media_type=answer.headers.get("content-type", "application/json"),
                        headers=_kept(answer.headers, BUFFERED_HEADERS))

    async def streamed(self, method: str, url: str, request: Request, *, timeout: httpx.Timeout,
                       keep: Tuple[str, ...], default_type: str, content=None,
                       retry_connect: bool = False) -> Response:
        """A file, passed on piece by piece as it arrives and never held in memory.

        ``content`` may be the request's own stream; ``retry_connect`` is then off, since a body half read
        cannot be sent again. ``keep`` names the answer's headers that are passed on.
        """
        headers, refusal = await self._admission.admit(method, request)
        if refusal is not None:
            return refusal
        opened = await self._open(method, url, request, headers, content=content, timeout=timeout,
                                  retry_connect=retry_connect)
        return opened if isinstance(opened, Response) else opened.relayed(default_type, keep)

    async def relay(self, method: str, url: str, request: Request, *, api_key: Optional[str] = None) -> Response:
        """A stream whose upstream decides what the answer is: its status and type are carried through.

        The MCP's GET answers an event stream, a JSON error or a refused handshake on the same route.
        """
        headers, refusal = await self._admission.admit(method, request, api_key=api_key)
        if refusal is not None:
            return refusal
        opened = await self._open(method, url, request, headers, content=await request.body())
        return opened if isinstance(opened, Response) else opened.relayed("application/json", MCP_HEADERS, UNBUFFERED)

    async def event_stream(self, method: str, url: str, request: Request) -> Response:
        """A row declared to answer server-sent events.

        Only a 2xx event stream is relayed as one. A refusal, or any other answer, reaches the caller with the
        service's own status and body.
        """
        headers, refusal = await self._admission.admit(method, request)
        if refusal is not None:
            return refusal
        opened = await self._open(method, url, request, headers, content=await request.body())
        if isinstance(opened, Response):
            return opened
        if opened.is_event_stream:
            return opened.streaming(headers={"Content-Type": "text/event-stream", **UNBUFFERED})
        return await opened.buffered("application/json")

    async def _open(self, method: str, url: str, request: Request, headers: dict, *, content=None,
                    timeout: Optional[httpx.Timeout] = None,
                    retry_connect: bool = False) -> Union["_Opened", Response]:
        """Open the upstream stream, or say which hop failed.

        The stream is open before any response is returned, so a failed connection is a 504 or 502 and
        never hides behind a 200.
        """
        stack = AsyncExitStack()
        deadline = {} if timeout is None else {"timeout": timeout}

        async def enter():
            return await stack.enter_async_context(self._downstream.open_stream(
                method, url, headers=headers, params=dict(request.query_params) or None, content=content, **deadline))

        try:
            upstream = await (_until_connected(enter) if retry_connect else enter())
        except (httpx.InvalidURL, httpx.RequestError) as error:
            await stack.aclose()
            return fault_response(url, error)
        _log("downstream_stream_opened", method, url, upstream.status_code)
        return _Opened(upstream, stack)


class _Opened:
    """An upstream answer whose head has arrived and whose body has not."""

    def __init__(self, upstream: StreamedResponse, stack: AsyncExitStack) -> None:
        self._upstream = upstream
        self._stack = stack

    @property
    def is_event_stream(self) -> bool:
        kind = self._upstream.headers.get("content-type") or ""
        return 200 <= self._upstream.status_code < 300 and kind.startswith("text/event-stream")

    async def body(self):
        """The pieces as they arrive. The upstream stream closes at the end, or when the client goes away."""
        async with self._stack:
            async for chunk in self._upstream.aiter_bytes():
                yield chunk

    def relayed(self, default_type: str, keep: Tuple[str, ...], extra: Optional[dict] = None) -> Response:
        """The answer under its own status and type, streamed."""
        headers = self._upstream.headers
        return self.streaming(status_code=self._upstream.status_code,
                              media_type=headers.get("content-type") or default_type,
                              headers={**_kept(headers, keep), **(extra or {})})

    def streaming(self, **kwargs) -> StreamingResponse:
        """The body as a streamed answer that closes the upstream stream however the answer ends."""
        return _ClosingStream(self._stack, self.body(), **kwargs)

    async def buffered(self, default_type: str) -> Response:
        """The answer read to its end."""
        content = b"".join([chunk async for chunk in self.body()])
        return Response(content=content, status_code=self._upstream.status_code,
                        media_type=self._upstream.headers.get("content-type") or default_type)


class _ClosingStream(StreamingResponse):
    """A streamed answer that closes its upstream stream when it ends, sent or not.

    A client that leaves before the first piece is sent ends the answer before ``body`` starts, so ``body``
    alone would never close the stream.
    """

    def __init__(self, stack: AsyncExitStack, content, **kwargs) -> None:
        super().__init__(content, **kwargs)
        self._stack = stack

    async def __call__(self, scope, receive, send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            await self._stack.aclose()


async def _until_connected(send: Callable[[], Awaitable[T]]) -> T:
    """``send()``, tried again while no connection opens, for at most ``CONNECT_RETRY_WINDOW_S``."""
    waited, attempt = 0.0, 0
    while True:
        try:
            return await send()
        except httpx.ConnectError:
            pause = _CONNECT_BACKOFF_S[min(attempt, len(_CONNECT_BACKOFF_S) - 1)]
            if waited + pause > CONNECT_RETRY_WINDOW_S:
                raise
            await _retry_sleep(pause)
            waited += pause
            attempt += 1


async def _retry_sleep(seconds: float) -> None:
    """The pause between connection attempts; tests replace it."""
    await asyncio.sleep(seconds)


def _kept(headers, names: Tuple[str, ...]) -> dict:
    return {name: headers[name] for name in names if name in headers}


def _log(event: str, method: str, url: str, status: int) -> None:
    log_event(event, audience="system", level="debug", span="proxy",
              fields={"method": method, "path": url, "downstream_status": status})


#: Methods whose repeat changes nothing: a timeout on any other may have left the request carried out.
_SAFE_METHODS = ("GET", "HEAD", "OPTIONS")


def fault_response(url: str, error: Exception, *, method: Optional[str] = None) -> Response:
    """What the caller is told when a hop failed.

    A URL that cannot be read is the caller's path parameter: 400. A service that is slow is a 504, one that
    cannot be reached a 502. The body names the hop (``gateway → meeting-api``) and says the service is
    Vexa's own, so nobody blames a connected provider or the caller's account. A timeout on a ``method`` that is
    not safe to repeat says the request may have been carried out, so nobody repeats it blind.
    """
    if isinstance(error, httpx.InvalidURL):
        return invalid_path_param_response()
    service = _service_of(url)
    timed_out = isinstance(error, httpx.TimeoutException)
    happened = "did not answer the gateway in time" if timed_out else "could not be reached by the gateway"
    next_step = ("It may still have carried out the request: check before you repeat it."
                 if timed_out and method is not None and method.upper() not in _SAFE_METHODS
                 else "Retry in a moment.")
    body = {
        "detail": "upstream timeout" if timed_out else f"upstream unreachable: {type(error).__name__}",
        "reason": "upstream_timeout" if timed_out else "upstream_unreachable",
        "source": "vexa",
        "hop": f"gateway → {service}",
        "message": (f"Vexa's {service} {happened}. This is Vexa's own service, not the connected service or your "
                    f"account. {next_step}"),
    }
    return Response(content=json.dumps(body, ensure_ascii=False), status_code=504 if timed_out else 502,
                    media_type="application/json")


def _service_of(url: str) -> str:
    try:
        return httpx.URL(url).host or "the service"
    except Exception:  # noqa: BLE001 — naming the hop must never be the thing that fails
        return "the service"


def invalid_path_param_response() -> Response:
    """400: a value in the path cannot be forwarded as data."""
    return Response(content=json.dumps({"detail": "invalid path parameter"}), status_code=400,
                    media_type="application/json")
