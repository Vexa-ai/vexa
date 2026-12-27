"""httpx transports that check and pin every request they send, redirects included.

A host that resolves to several checked addresses is dialled at each in turn, in the resolver's
order, until one connects: a host whose first address refuses the connection, has no route, or
does not answer within the client's connect timeout is still reached at the next one. Each address
gets the whole connect timeout, so a host whose addresses all hang takes that long for each. A
failed TLS handshake counts as a failure to connect and moves on too; each try still names the
original host for TLS. Only the last address's error is raised. Any other error, or an answer, ends
the request; nothing of the body is sent before a connection is made.

A connection serves one request. httpx finds a kept one by its address, and here that is the checked IP address,
which several hosts can share: a second host would be asked over the first one's connection, under its TLS name."""
from __future__ import annotations

from typing import Any, List, Optional

from vexa_shared.outbound_url.addresses import Resolver, literal_address
from vexa_shared.outbound_url.allowance import OperatorAllowance
from vexa_shared.outbound_url.check import revalidate_at_connect, revalidate_at_connect_async


def build_pinned_transport(inner: Any = None, resolver: Optional[Resolver] = None,
                           allow: Optional[OperatorAllowance] = None) -> Any:
    """An ``httpx.AsyncBaseTransport`` that checks and pins every request it sends.
    ``allow`` is an operator's allowance for the one kind of fetch this transport serves."""
    import httpx

    base = inner if inner is not None else httpx.AsyncHTTPTransport(limits=_none_kept())

    class _PinnedTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: "httpx.Request") -> "httpx.Response":
            tries = _pinned(request, await revalidate_at_connect_async(request.url.host, resolver, allow))
            for pinned in tries[:-1]:
                try:
                    return await base.handle_async_request(pinned)
                except (httpx.ConnectError, httpx.ConnectTimeout):
                    continue
            return await base.handle_async_request(tries[-1])

        async def aclose(self) -> None:
            await base.aclose()

    return _PinnedTransport()


def build_pinned_sync_transport(inner: Any = None, resolver: Optional[Resolver] = None,
                                allow: Optional[OperatorAllowance] = None) -> Any:
    """The same, as an ``httpx.BaseTransport`` for a synchronous client."""
    import httpx

    base = inner if inner is not None else httpx.HTTPTransport(limits=_none_kept())

    class _PinnedSyncTransport(httpx.BaseTransport):
        def handle_request(self, request: "httpx.Request") -> "httpx.Response":
            tries = _pinned(request, revalidate_at_connect(request.url.host, resolver, allow))
            for pinned in tries[:-1]:
                try:
                    return base.handle_request(pinned)
                except (httpx.ConnectError, httpx.ConnectTimeout):
                    continue
            return base.handle_request(tries[-1])

        def close(self) -> None:
            base.close()

    return _PinnedSyncTransport()


def _none_kept() -> Any:
    """httpx's own limit on connections at once, with none kept after its answer."""
    import httpx

    return httpx.Limits(max_connections=100, max_keepalive_connections=0)


def _pinned(request: Any, ips: List[str]) -> list:
    """The requests to try in turn, one for each checked address, with the original Host header and TLS name.
    The client's own request stays as it is, since httpx makes the next request of a redirect from it: a changed
    one would hand the first host's TLS name on to the next host."""
    import httpx

    host = request.url.host
    if literal_address(host) is not None:
        return [request]                         # a literal address, already checked: dial as is
    headers = httpx.Headers(request.headers)
    headers.setdefault("Host", request.url.netloc.decode("ascii"))
    return [httpx.Request(request.method, request.url.copy_with(host=ip), headers=headers,
                          stream=request.stream, extensions={**request.extensions, "sni_hostname": host})
            for ip in ips]
