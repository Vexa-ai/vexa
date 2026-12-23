"""httpx transports that check and pin every request they send, redirects included."""
from __future__ import annotations

from typing import Any, Optional

from vexa_shared.outbound_url.addresses import Resolver, literal_address
from vexa_shared.outbound_url.allowance import OperatorAllowance
from vexa_shared.outbound_url.check import revalidate_at_connect


def build_pinned_transport(inner: Any = None, resolver: Optional[Resolver] = None,
                           allow: Optional[OperatorAllowance] = None) -> Any:
    """An ``httpx.AsyncBaseTransport`` that checks and pins every request it sends.
    ``allow`` is an operator's allowance for the one kind of fetch this transport serves."""
    import httpx

    base = inner if inner is not None else httpx.AsyncHTTPTransport()

    class _PinnedTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: "httpx.Request") -> "httpx.Response":
            return await base.handle_async_request(_pinned(request, resolver, allow))

        async def aclose(self) -> None:
            await base.aclose()

    return _PinnedTransport()


def build_pinned_sync_transport(inner: Any = None, resolver: Optional[Resolver] = None,
                                allow: Optional[OperatorAllowance] = None) -> Any:
    """The same, as an ``httpx.BaseTransport`` for a synchronous client."""
    import httpx

    base = inner if inner is not None else httpx.HTTPTransport()

    class _PinnedSyncTransport(httpx.BaseTransport):
        def handle_request(self, request: "httpx.Request") -> "httpx.Response":
            return base.handle_request(_pinned(request, resolver, allow))

        def close(self) -> None:
            base.close()

    return _PinnedSyncTransport()


def _pinned(request: Any, resolver: Optional[Resolver],
            allow: Optional[OperatorAllowance] = None) -> Any:
    """The request to send: to a checked address, with the original Host header and TLS name. The client's own
    request stays as it is, since httpx makes the next request of a redirect from it: a changed one would hand
    the first host's TLS name on to the next host."""
    import httpx

    host = request.url.host
    ips = revalidate_at_connect(host, resolver, allow)
    if literal_address(host) is not None:
        return request                           # a literal address, already checked: dial as is
    headers = httpx.Headers(request.headers)
    headers.setdefault("Host", request.url.netloc.decode("ascii"))
    return httpx.Request(request.method, request.url.copy_with(host=ips[0]), headers=headers,
                         stream=request.stream, extensions={**request.extensions, "sni_hostname": host})
