"""internal_gateway.py · the one address inside this deployment that a person's own key may be sent to.

A person's own service (connect/own_key.py) is reached at public addresses only. A deployment whose gateway has no public address can name
it once, in VEXA_CONNECTIONS_INTERNAL_GATEWAY. A record whose host is exactly that name is then called at the setting's scheme and
port, and every address the name resolves to must be a private one: never loopback, link-local or a cloud's metadata service, and
never a mix. The request is pinned to a checked address, as every other call is (outside/address.py). Unset, nothing here is reached. The
setting is the operator's; nothing a record holds can change or widen it.
"""
from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass
from typing import Any, List, Optional
from urllib.parse import urlsplit

from . import address as ssrf

KEY = "VEXA_CONNECTIONS_INTERNAL_GATEWAY"
_NAME = re.compile(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*")
_PRIVATE = tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7"))
_METADATA = ipaddress.ip_network("fd00:ec2::/32")


@dataclass(frozen=True)
class InternalGateway:
    scheme: str
    host: str
    port: int

    @property
    def address(self) -> str:
        """as a person reads it: the port only when it is not the scheme's own"""
        return f"{self.scheme}://{self.host}" + ("" if self.port == (443 if self.scheme == "https" else 80) else f":{self.port}")


def parse(text: str) -> InternalGateway:
    """http(s)://name[:port] with nothing after it, else ValueError. The name is never an address or a name of this machine."""
    parts = urlsplit(text)
    host, port = parts.hostname or "", parts.port
    if parts.scheme not in ("http", "https") or parts.netloc != (host if port is None else f"{host}:{port}") or text != f"{parts.scheme}://{parts.netloc}" or port == 0:
        raise ValueError(KEY)
    if len(host) > 253 or not _NAME.fullmatch(host) or ssrf.literal_address(host) is not None or ssrf.names_this_machine(host):
        raise ValueError(KEY)
    return InternalGateway(parts.scheme, host, port or (443 if parts.scheme == "https" else 80))


def _inside(address: str) -> bool:
    ip = ssrf.literal_address(address)
    return ip is not None and any(ip in net for net in _PRIVATE) and ip not in _METADATA and not ssrf.embedded_ipv4(ip)


def _addresses(host: str, resolver: Optional[ssrf.Resolver]) -> List[str]:
    found = (resolver or ssrf.resolve_host)(host)
    if not found or not all(_inside(a) for a in found):
        raise ssrf.SSRFError("the internal gateway did not resolve to private addresses alone")
    return found


def transport(gateway: InternalGateway, inner: Any = None, resolver: Optional[ssrf.Resolver] = None) -> Any:
    """an httpx transport that sends https://<the gateway's name>/... to the gateway and refuses every other host or port"""
    import httpx

    base = inner if inner is not None else httpx.HTTPTransport()

    class _GatewayTransport(httpx.BaseTransport):
        def handle_request(self, request: "httpx.Request") -> "httpx.Response":
            if (request.url.scheme, request.url.host, request.url.port) != ("https", gateway.host, None):
                raise ssrf.SSRFError(ssrf.REFUSED)
            address = _addresses(gateway.host, resolver)[0]
            named = request.url.copy_with(scheme=gateway.scheme, port=gateway.port)
            request.headers["Host"] = named.netloc.decode("ascii")
            request.extensions = {**request.extensions, "sni_hostname": gateway.host}
            request.url = named.copy_with(host=address)
            return base.handle_request(request)

        def close(self) -> None:
            base.close()

    return _GatewayTransport()
