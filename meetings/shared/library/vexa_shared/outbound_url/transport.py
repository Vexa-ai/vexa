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
            _pin(request, resolver, allow)
            return await base.handle_async_request(request)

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
            _pin(request, resolver, allow)
            return base.handle_request(request)

        def close(self) -> None:
            base.close()

    return _PinnedSyncTransport()


def _pin(request: Any, resolver: Optional[Resolver],
         allow: Optional[OperatorAllowance] = None) -> None:
    """Point ``request`` at a checked address, keeping the original Host header and TLS SNI."""
    host = request.url.host
    ips = revalidate_at_connect(host, resolver, allow)
    if literal_address(host) is not None:
        return                                   # a literal address, already checked: dial as is
    request.headers.setdefault("Host", request.url.netloc.decode("ascii"))
    request.extensions = dict(request.extensions)
    request.extensions["sni_hostname"] = host
    request.url = request.url.copy_with(host=ips[0])
